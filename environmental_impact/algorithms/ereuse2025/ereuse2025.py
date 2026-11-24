from __future__ import annotations

import os
from typing import TYPE_CHECKING

from device.models import Device
from ..algorithm_interface import EnvironmentImpactAlgorithm
from environmental_impact.models import EnvironmentalImpact, DeviceEnvironmentalProfile
from environmental_impact.algorithms import common
from .carbon_intensity import carbon_intensity, get_default_country_code
from .lifecycle_extractors import get_evidences_data_from_device
from .disk_change_detector import detect_disk_changes
from .time_calculations import calculate_total_usage_time, calculate_reuse_time

if TYPE_CHECKING:
    from user.models import Institution


class EReuse2025EnvironmentalImpactAlgorithm(EnvironmentImpactAlgorithm):

    algorithm_constants = {
        "AVG_KWATTS_DESKTOP_IDLE": 0.039,
        "AVG_KWATTS_LAPTOP_IDLE": 0.016,
        "AVG_KWATTS_DEFAULT_IDLE": 0.02,  # TODO Default average power consumption??
        "MEAN_PERCENTAGE_DEVICE_IS_SLEEPING": 0.2562,  # From energy star DB
        "AVG_KWATTS_DESKTOP_SLEEP": 0.0016,
        "AVG_KWATTS_LAPTOP_SLEEP": 0.0005,
        "AVG_KWATTS_DEFAULT_SLEEP": 0.001,  # TODO Default sleep power consumption?
    }

    def get_device_environmental_impact(
        self, device: Device, institution: Institution | None = None
    ) -> EnvironmentalImpact:
        env_impact = EnvironmentalImpact()
        env_impact.constants = self.algorithm_constants
        lifecycle_metrics = self._calculate_lifecycle_metrics(device)
        total_usage_time = lifecycle_metrics["total_usage_time"]
        device_type = self._get_normalized_device_type(device.type)
        country_code = self._get_country_code(device, institution)
        carbon_intensity_factor, country_warning = (
            carbon_intensity.resolve_carbon_intensity_factor(country_code)
        )
        kg_CO2e = self._compute_co2_emissions_while_in_use_with_lifecycle(
            total_usage_time, device_type, carbon_intensity_factor
        )
        env_impact.kg_CO2e.update(kg_CO2e)
        env_impact.docs = common.render_algorithm_docs(
            "docs.md", os.path.dirname(__file__)
        )
        env_impact.relevant_input_data = {
            "total_usage_time": total_usage_time,
            "reuse_time": lifecycle_metrics["reuse_time"],
            "evidence_count": lifecycle_metrics["evidence_count"],
            "disk_change_count": lifecycle_metrics["disk_change_count"],
            "hours_in_sleep_mode": self._get_time_while_in_sleep_mode(total_usage_time),
            "energy_kwh": round(
                self._compute_energy_consumption_in_kwh(total_usage_time, device_type), 2
            ),
            "country_code": country_code,
            "carbon_intensity_factor": carbon_intensity_factor,
            "device_type": device_type,
        }
        if country_warning:
            env_impact.relevant_input_data["warnings"] = [country_warning]
        return env_impact

    def _get_country_code(
        self, device: Device, institution: Institution | None = None
    ) -> str:
        owner = institution or getattr(device, "owner", None)
        if getattr(owner, "pk", None):
            profile = DeviceEnvironmentalProfile.objects.filter(
                device_chid=device.id,
                owner=owner,
            ).first()
            if profile and profile.country:
                return profile.country.upper()
        country_code = getattr(owner, "country", None)
        if not country_code:
            return get_default_country_code()
        return country_code.upper()

    def _get_normalized_device_type(self, device_type: str) -> str:
        if device_type in [
            Device.Types.DESKTOP,
            Device.Types.LAPTOP,
            Device.Types.SMARTPHONE,
        ]:
            return device_type
        return "Unknown"

    def _calculate_lifecycle_metrics(self, device: Device) -> dict:
        """
        Calculate lifecycle metrics (T_T, T_R) from all device evidences.

        Returns dict with total_usage_time, reuse_time, evidence_count,
        and disk_change_count.
        """
        evidences_data = get_evidences_data_from_device(device)

        if not evidences_data:
            # Fallback to single evidence if no evidences found
            return {
                "total_usage_time": common.get_poh_from_device(device),
                "reuse_time": 0,
                "evidence_count": 1 if device.last_evidence else 0,
                "disk_change_count": 0,
            }

        disk_change_indices = detect_disk_changes(evidences_data)
        total_usage_time = calculate_total_usage_time(
            evidences_data, disk_change_indices
        )
        reuse_time = calculate_reuse_time(evidences_data)

        return {
            "total_usage_time": total_usage_time,
            "reuse_time": reuse_time,
            "evidence_count": len(evidences_data),
            "disk_change_count": len(disk_change_indices),
        }

    def _compute_energy_consumption_in_kwh(
        self, total_usage_time: int, device_type: str
    ) -> float:
        """Estimated electricity used over the lifecycle (idle + sleep)."""
        energy_kwh_idle = self._compute_energy_consumption_in_kwh_while_idle(
            total_usage_time, device_type
        )
        energy_kwh_sleeping = self._compute_energy_consumption_while_sleeping(
            total_usage_time, device_type
        )
        return energy_kwh_idle + energy_kwh_sleeping

    def _compute_co2_emissions_while_in_use_with_lifecycle(
        self, total_usage_time: int, device_type: str, carbon_intensity_factor: float
    ) -> dict:
        """Compute CO2 emissions using lifecycle total usage time."""
        energy_kwh = self._compute_energy_consumption_in_kwh(
            total_usage_time, device_type
        )
        kgco2e_consumption_in_use = carbon_intensity_factor * energy_kwh / 1000
        return {
            "in_use": kgco2e_consumption_in_use,
            "carbon_intensity_factor": carbon_intensity_factor,
        }

    def _compute_co2_emissions_while_in_use(
        self, device: Device, institution: Institution | None = None
    ) -> dict:
        power_on_hours = common.get_poh_from_device(device)
        device_type = self._get_normalized_device_type(device.type)
        country_code = self._get_country_code(device, institution)
        carbon_intensity_factor, _ = carbon_intensity.resolve_carbon_intensity_factor(
            country_code
        )
        energy_kwh_idle = self._compute_energy_consumption_in_kwh_while_idle(
            power_on_hours, device_type
        )
        energy_kwh_sleeping = self._compute_energy_consumption_while_sleeping(
            power_on_hours, device_type
        )
        kgco2e_consumption_in_use = (
            carbon_intensity_factor * (energy_kwh_idle + energy_kwh_sleeping) / 1000
        )
        return {
            "in_use": kgco2e_consumption_in_use,
            "carbon_intensity_factor": carbon_intensity_factor,
        }

    def _compute_energy_consumption_in_kwh_while_idle(
        self, power_on_hours: int, device_type: str
    ) -> float:
        # TODO we need change this for customization types
        if device_type == Device.Types.DESKTOP:
            kwatts = self.algorithm_constants["AVG_KWATTS_DESKTOP_IDLE"]
        elif device_type == Device.Types.LAPTOP:
            kwatts = self.algorithm_constants["AVG_KWATTS_LAPTOP_IDLE"]
        elif device_type in Device.Types.values:
            kwatts = self.algorithm_constants["AVG_KWATTS_DEFAULT_IDLE"]
        else:
            kwatts = self.algorithm_constants["AVG_KWATTS_DEFAULT_IDLE"]
        return power_on_hours * kwatts

    def _get_time_while_in_sleep_mode(self, power_on_hours: int) -> int:
        time_in_sleep_mode = (
            self.algorithm_constants["MEAN_PERCENTAGE_DEVICE_IS_SLEEPING"]
            * power_on_hours
        ) / (1 - self.algorithm_constants["MEAN_PERCENTAGE_DEVICE_IS_SLEEPING"])
        return int(time_in_sleep_mode)

    def _compute_energy_consumption_while_sleeping(
        self, power_on_hours: int, device_type: str
    ) -> float:
        time_in_sleep_mode = self._get_time_while_in_sleep_mode(power_on_hours)
        if device_type == Device.Types.DESKTOP:
            kwatts = self.algorithm_constants["AVG_KWATTS_DESKTOP_SLEEP"]
        elif device_type == Device.Types.LAPTOP:
            kwatts = self.algorithm_constants["AVG_KWATTS_LAPTOP_SLEEP"]
        elif device_type in Device.Types.values:
            kwatts = self.algorithm_constants["AVG_KWATTS_DEFAULT_SLEEP"]
        else:
            kwatts = self.algorithm_constants["AVG_KWATTS_DEFAULT_SLEEP"]
        return time_in_sleep_mode * kwatts

    def get_lot_environmental_impact(
        self, devices: list[Device], institution: Institution | None = None
    ) -> EnvironmentalImpact:
        env_impact = EnvironmentalImpact()
        env_impact.constants = self.algorithm_constants
        total_kg_CO2e = {"in_use": 0.0}
        total_usage_time = 0
        total_reuse_time = 0
        device_types_count = {}
        countries_count = {}
        total_energy_kwh = 0.0
        warnings = []
        for device in devices:
            device_env_impact = self.get_device_environmental_impact(device, institution)
            device_kg_CO2e = device_env_impact.kg_CO2e.get("in_use", 0.0)
            total_kg_CO2e["in_use"] += device_kg_CO2e
            data = device_env_impact.relevant_input_data
            total_usage_time += data.get("total_usage_time", 0)
            total_reuse_time += data.get("reuse_time", 0)
            d_type = data.get("device_type", "Unknown")
            device_types_count[d_type] = device_types_count.get(d_type, 0) + 1
            device_country = data.get("country_code")
            countries_count[device_country] = countries_count.get(device_country, 0) + 1
            total_energy_kwh += data.get("energy_kwh", 0.0)
            for warning in data.get("warnings", []):
                if warning not in warnings:
                    warnings.append(warning)

        # Each device is converted with its own country factor. A lot that
        # spans several countries has no single country, so report the
        # breakdown and the energy-weighted factor that yields the total.
        country_breakdown = None
        if len(countries_count) > 1:
            country_code = None
            country_breakdown = ", ".join(
                f"{code}: {count}"
                for code, count in sorted(
                    countries_count.items(), key=lambda item: (-item[1], item[0] or "")
                )
            )
            carbon_intensity_factor = (
                round(total_kg_CO2e["in_use"] * 1000 / total_energy_kwh, 3)
                if total_energy_kwh
                else None
            )
        else:
            country_code = next(iter(countries_count), None) or get_default_country_code()
            carbon_intensity_factor, _ = carbon_intensity.resolve_carbon_intensity_factor(
                country_code
            )
        env_impact.kg_CO2e = total_kg_CO2e
        env_impact.docs = common.render_algorithm_docs(
            "docs.md", os.path.dirname(__file__)
        )
        device_types_str = ", ".join(
            [f"{k}: {v}" for k, v in device_types_count.items()]
        )
        env_impact.relevant_input_data = {
            "total_devices": len(devices),
            "total_usage_time": total_usage_time,
            "total_reuse_time": total_reuse_time,
            "total_energy_kwh": round(total_energy_kwh, 2),
            "device_types_breakdown": device_types_str,
            "country_code": country_code,
            "carbon_intensity_factor": carbon_intensity_factor,
        }
        if country_breakdown:
            env_impact.relevant_input_data["country_breakdown"] = country_breakdown
        if warnings:
            env_impact.relevant_input_data["warnings"] = warnings
        return env_impact
