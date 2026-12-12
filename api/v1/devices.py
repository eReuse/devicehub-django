import math
import logging
from ninja import Router, Query
from ninja.errors import HttpError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _

from evidence.models import UserProperty, RootAlias, SystemProperty
from device.models import Device, ProductCache
from action.models import DeviceLog, Note, State, StateDefinition
from user.models import InstitutionDPPSettings

from api.auth import GlobalAuth
from api.v1.schemas import (
    BulkPropertyIn,
    DeviceListResponse,
    DeviceStateOut,
    DeviceStateUpdateIn,
    DeviceStateUpdateOut,
    DeviceWithLogsOut,
    MessageOut,
    OperationResult,
    PropertyIn,
    SuccessResponse,
)

from api.v1.utils import get_device_instance, check_valid_ids, get_all_search_results, build_device_response_list, build_bulk_device_export_dict


logger = logging.getLogger('django')
router = Router(tags=["Devices"])

def _log_registry(_uuid, msg, user):
    DeviceLog.objects.create(
        snapshot_uuid=_uuid,
        event=msg,
        user=user,
        institution=user.institution
    )

@router.get(
    "/devices/{device_id}/properties/{key}/",
    response={200: SuccessResponse, 400: MessageOut, 403: MessageOut, 404: MessageOut},
    summary=_("Retrieve a specific device property"),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def get_property(request, device_id: str, key: str):
    try:
        device = get_device_instance(device_id, request.auth)
        prop = UserProperty.objects.get(owner=request.auth.institution, device_id=device.id, key=key)
        return {"status": "success", "property": {"key": prop.key, "value": prop.value, "device_id": device.id, "created_at": prop.created}}
    except UserProperty.DoesNotExist: raise HttpError(404, "Property not found")


@router.delete(
    "/devices/{device_id}/properties/{key}/",
    response={200: SuccessResponse, 400: MessageOut, 403: MessageOut, 404: MessageOut},
    summary=_("Remove a device's user property"),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def delete_property(request, device_id: str, key: str):
    user = request.auth
    try:
        device = get_device_instance(device_id, user)
        prop = UserProperty.objects.get(owner=user.institution, device_id=device.id, key=key)
        old_key, old_value, prop_time = prop.key, prop.value, prop.created
        prop.delete()
        if device.last_evidence: _log_registry(device.last_evidence.uuid, f"<Deleted> User Property: {old_key}:{old_value}", user)
        return {"status": "success", "property": {"key": old_key, "value": old_value, "device_id": device.id, "created_at": prop_time}, "action": "deleted"}
    except UserProperty.DoesNotExist: raise HttpError(404, "Property not found")


@router.post(
    "/devices/{device_id}/properties/{key}/",
    response={200: SuccessResponse, 201: SuccessResponse, 400: MessageOut, 403: MessageOut, 404: MessageOut},
    summary=_("Create or update device's user property"),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def set_property(request, device_id: str, key: str, data: PropertyIn):
    user = request.auth
    try:
        device = get_device_instance(device_id, user)
        try:
            prop = UserProperty.objects.get(owner=user.institution, device_id=device.id, key=key)
            old_value, prop.value = prop.value, data.value
            prop.save()
            action, status_code, log_msg = "updated", 200, f"<Updated> UserProperty: {key}: {old_value} to {key}: {data.value}"
        except UserProperty.DoesNotExist:
            prop = UserProperty.objects.create(device_id=device.id, type=UserProperty.Type.USER, key=key, value=data.value, owner=user.institution, user=user)
            action, status_code, log_msg = "created", 201, f"<Created> UserProperty: {key}: {data.value}"

        if device.last_evidence: _log_registry(device.last_evidence.uuid, log_msg, user)
        return status_code, {"status": "success", "action": action, "property": {"key": prop.key, "value": prop.value, "device_id": device.id, "created_at": prop.created}}
    except IntegrityError: raise HttpError(400, "Integrity error.")


@router.get(
    "/{device_id}/logs/",
    response={200: DeviceWithLogsOut, 403: MessageOut, 404: MessageOut},
    summary=_("Get device details and audit logs"),
    description=_("""
    Retrieves the complete hardware/software specifications of a device
    alongside its historical timeline of events (property changes, state changes, etc.).
    """),
    tags=["Devices"],
    auth=GlobalAuth()
)
def get_device_logs(request, device_id: str):
    user = request.auth
    institution = user.institution
    try:
        device = get_device_instance(device_id, user)
        devices_export = build_device_response_list([device.id], institution)
        dev_data = devices_export[0] if devices_export else {}

        aliases = RootAlias.physical_aliases(institution, device.id)
        uuids = SystemProperty.objects.filter(owner=institution, value__in=aliases).values_list('uuid', flat=True)

        logs_qs = DeviceLog.objects.filter(institution=institution, snapshot_uuid__in=uuids).select_related('user').order_by('-date')
        logs_data = [
            {"event": log.event, "date": log.date, "user": log.user.username if log.user else "System", "snapshot_uuid": str(log.snapshot_uuid)}
            for log in logs_qs
        ]
        return {"device": dev_data, "logs": logs_data}
    except HttpError: raise
    except Exception as e:
        logger.exception(f"Error fetching logs for {device_id}")
        raise HttpError(500, "Internal server error")


def _device_state_data(device, institution, lock=False):
    root = Device.get_canonical_id_for(device.id, institution)
    aliases = RootAlias.physical_aliases(institution, root)
    properties = SystemProperty.objects.filter(
        owner=institution,
        value__in=aliases,
    ).order_by('-created')
    if lock:
        properties = properties.select_for_update()

    snapshot_uuid = properties.values_list('uuid', flat=True).first()
    if not snapshot_uuid:
        raise HttpError(404, "Device does not have any evidence")

    state_qs = State.objects.select_related('state_definition').filter(
        institution=institution,
        root=root,
    )
    if lock:
        state_qs = state_qs.select_for_update()
    current = state_qs.first()
    available_states = list(
        StateDefinition.objects.filter(institution=institution)
        .order_by('order', 'pk')
        .values_list('state', flat=True)
    )
    return root, snapshot_uuid, current, available_states


@router.get(
    "/{device_id}/state/",
    response={200: DeviceStateOut, 403: MessageOut, 404: MessageOut},
    summary=_("Get a device's current state"),
    tags=["Device States"],
    auth=GlobalAuth(),
)
def get_device_state(request, device_id: str):
    device = get_device_instance(device_id, request.auth)
    _root, _snapshot_uuid, current, available_states = _device_state_data(
        device, request.auth.institution
    )
    return {
        "device_id": device.id,
        "current_state": current.state if current else None,
        "available_states": available_states,
    }


@router.post(
    "/{device_id}/state/",
    response={
        200: DeviceStateUpdateOut,
        403: MessageOut,
        404: MessageOut,
        409: MessageOut,
        422: MessageOut,
    },
    summary=_("Change a device's state"),
    tags=["Device States"],
    auth=GlobalAuth(),
)
def update_device_state(request, device_id: str, data: DeviceStateUpdateIn):
    user = request.auth
    institution = user.institution
    device = get_device_instance(device_id, user)

    with transaction.atomic():
        root, snapshot_uuid, current, available_states = _device_state_data(
            device, institution, lock=True
        )
        previous_state = current.state if current else None

        # A retried request is successful even if its precondition now looks stale.
        if previous_state == data.state:
            return {
                "device_id": device.id,
                "previous_state": previous_state,
                "current_state": previous_state,
                "available_states": available_states,
                "changed": False,
            }

        if previous_state != data.expected_previous_state:
            raise HttpError(409, "Device state changed since it was read")

        state_definition = StateDefinition.objects.filter(
            institution=institution,
            state=data.state,
        ).first()
        if not state_definition:
            raise HttpError(422, "State is not valid for this institution")

        dpp_enabled = InstitutionDPPSettings.objects.filter(
            institution=institution,
            dpp_enabled=True,
        ).exists()
        if state_definition.auto_issue_dte and dpp_enabled:
            raise HttpError(
                409,
                "This state issues a traceability credential; use the DeviceHub web interface",
            )

        State.change(institution, root, state_definition, user=user)
        DeviceLog.objects.create(
            snapshot_uuid=snapshot_uuid,
            event=_("<Created> State '{new}'. Previous State: '{prev}'").format(
                new=data.state,
                prev=previous_state or _("None"),
            ),
            user=user,
            institution=institution,
        )

        comment = (data.comment or '').strip()
        if comment:
            Note.objects.create(
                snapshot_uuid=snapshot_uuid,
                description=comment,
                user=user,
                institution=institution,
            )
            DeviceLog.objects.create(
                snapshot_uuid=snapshot_uuid,
                event=_("<Created> Note: '{}'").format(comment),
                user=user,
                institution=institution,
            )

    return {
        "device_id": device.id,
        "previous_state": previous_state,
        "current_state": data.state,
        "available_states": available_states,
        "changed": True,
    }


@router.post(
    "/bulk-properties/",
    response={200: OperationResult, 207: OperationResult, 400: MessageOut, 403: MessageOut, 422: MessageOut},
    summary=_("Bulk assign a user property"),
    description=_("""
    Assigns or updates a specific UserProperty across multiple devices simultaneously.

    Accepts partial hashes, short IDs, or exact aliases. Ambiguous identifiers are rejected.

    Returns:
    - 200: Property successfully applied to all devices
    - 207: Partial success (some identifiers were invalid/ambiguous)
    - 422: No valid devices provided
    """),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def bulk_assign_properties(request, data: BulkPropertyIn):
    user = request.auth
    institution = user.institution

    try:
        valid_ids, invalid_ids = check_valid_ids(data.device_ids, institution)
        if not valid_ids: raise HttpError(422, "No valid device IDs provided")

        existing_map = {p.device_id: p for p in UserProperty.objects.filter(owner=institution, device_id__in=valid_ids, key=data.key, type=UserProperty.Type.USER)}
        devices = [Device(id=id, owner=institution) for id in valid_ids]

        props_to_create, props_to_update, logs_to_create = [], [], []

        for device in devices:
            if device.id in existing_map:
                prop = existing_map[device.id]
                log_msg = f"<Updated> UserProperty: {data.key}: {prop.value} to {data.key}: {data.value}"
                prop.value = data.value
                props_to_update.append(prop)
            else:
                props_to_create.append(UserProperty(device_id=device.id, type=UserProperty.Type.USER, key=data.key, value=data.value, owner=institution, user=user))
                log_msg = f"<Created> UserProperty: {data.key}: {data.value}"

            if hasattr(device, 'last_evidence') and device.last_evidence:
                logs_to_create.append(DeviceLog(institution=institution, user=user, event=log_msg, snapshot_uuid=device.last_evidence.uuid))

        if props_to_create: UserProperty.objects.bulk_create(props_to_create, ignore_conflicts=True)
        if props_to_update: UserProperty.objects.bulk_update(props_to_update, fields=['value'])
        if logs_to_create: DeviceLog.objects.bulk_create(logs_to_create)

        return (200 if not invalid_ids else 207), OperationResult(
            success=True, processed_ids=list(valid_ids), invalid_ids=list(invalid_ids),
            message="Some IDs were invalid or ambiguous" if invalid_ids else f"Property '{data.key}' successfully applied."
        )
    except Exception as e:
        logger.exception("Error executing bulk property assignment")
        raise HttpError(500, "Internal server error")


@router.get(
    "/",
    response={200: DeviceListResponse, 403: MessageOut},
    summary=_("Retrieve all devices (Paginated)"),
    description=_("""
    Get all devices across the institution with pagination.
    """),
    tags=["Devices"],
    auth=GlobalAuth(),
)
def list_all_devices(
    request,
    q: str = Query(None, description="Optional search query (ShortID or Text)"),
    prop_key: str = Query(None, description="Filter by UserProperty key"),
    prop_value: str = Query(None, description="Filter by UserProperty value"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(50, ge=1, le=50, description="Items per page")
):
    user = request.auth
    institution = user.institution

    # apply filters
    valid_ids_set = None
    if prop_key or prop_value:
        prop_qs = UserProperty.objects.filter(owner=institution, type=UserProperty.Type.USER)
        if prop_key: prop_qs = prop_qs.filter(key=prop_key)
        if prop_value: prop_qs = prop_qs.filter(value=prop_value)
        valid_ids_set = set(prop_qs.values_list("device_id", flat=True))

    # search
    if q and q.strip():
        search_ids = get_all_search_results(q.strip(), institution)
        chids_ordered = [x for x in search_ids if (valid_ids_set is None or x in valid_ids_set)]
    else:
        cache_qs = ProductCache.objects.filter(owner=institution).order_by('-last_updated')
        if valid_ids_set is not None:
            cache_qs = cache_qs.filter(root__in=valid_ids_set)
        chids_ordered = list(cache_qs.values_list('root', flat=True))

    total_items = len(chids_ordered)
    total_pages = math.ceil(total_items / size) if total_items > 0 else 1

    if total_items == 0 or page > total_pages:
        return DeviceListResponse(
            pagination={"total_items": total_items, "total_pages": total_pages, "current_page": page, "page_size": size},
            devices=[]
        )

    # slice then fetch device data
    offset = (page - 1) * size
    chids_page = chids_ordered[offset : offset + size]

    devices_export = build_device_response_list(chids_page, institution)

    return DeviceListResponse(
        pagination={"total_items": total_items, "total_pages": total_pages, "current_page": page, "page_size": size},
        devices=devices_export
    )

@router.get(
    "/properties/keys/",
    response={200: list[str], 403: MessageOut},
    summary=_("Get all unique property keys"),
    description=_("Retrieves an alphabetical list of all distinct UserProperty keys currently in use by the institution."),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def get_property_keys(request):
    institution = request.auth.institution

    keys = UserProperty.objects.filter(
        owner=institution,
        type=UserProperty.Type.USER
    ).values_list('key', flat=True).distinct().order_by('key')

    return 200, list(keys)


@router.get(
    "/properties/{key}/values/",
    response={200: list[str], 403: MessageOut},
    summary=_("Get all unique values for a property key"),
    description=_("Retrieves an alphabetical list of all distinct values assigned to a specific UserProperty key."),
    tags=["Device Properties"],
    auth=GlobalAuth()
)
def get_property_values(request, key: str):
    institution = request.auth.institution

    values = UserProperty.objects.filter(
        owner=institution,
        key=key,
        type=UserProperty.Type.USER
    ).values_list('value', flat=True).distinct().order_by('value')

    return 200, list(values)
