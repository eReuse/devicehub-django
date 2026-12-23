FROM python:3.13-trixie

# last line is dependencies for weasyprint (for generating pdfs in lafede pilot) https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#debian-11
RUN apt update && \
    apt-get install -y \
    python3-xapian \
    postgresql-client \
    gosu \
    git \
    sqlite3 \
    curl \
    jq \
    time \
    vim \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-cat \
    tesseract-ocr-spa \
    zbar-tools \
    imagemagick \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/devicehub-django

# reduce size (python specifics) -> src https://stackoverflow.com/questions/74616667/removing-pip-cache-after-installing-dependencies-in-docker-image
ENV PYTHONDONTWRITEBYTECODE=1
# here document in dockerfile src https://stackoverflow.com/questions/40359282/launch-a-cat-command-unix-into-dockerfile
RUN cat > /etc/pip.conf <<END
[install]
compile = no

[global]
no-cache-dir = True
END

COPY ./pyproject.toml /opt/devicehub-django
COPY ./uv.lock /opt/devicehub-django
RUN pip install --no-cache-dir uv

RUN uv sync --locked --no-install-project
#RUN pip install -r requirements.txt
# TODO hardcoded, is ignored in requirements.txt

# TODO hardcoded, not in pyproject.toml
#RUN uv pip install --python /opt/venv/bin/python \
#    --default-index https://test.pypi.org/simple/ ereuseapitest==0.0.14

RUN pip install -i https://test.pypi.org/simple/ ereuseapitest==0.0.14

# TODO Is there a better way?
#   Set PYTHONPATH to include the directory with the xapian module
ENV PYTHONPATH="${PYTHONPATH}:/usr/lib/python3/dist-packages"

COPY . /opt/devicehub-django

RUN uv sync --locked

COPY docker/devicehub-django.entrypoint.sh /

ENTRYPOINT sh /devicehub-django.entrypoint.sh
