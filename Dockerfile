FROM ubuntu:24.04

COPY . /app

WORKDIR /app

RUN apt-get update  \
    && apt-get install -y python3-pip python3-venv firefox wget


ENV PATH=/app/app/venv/bin:$PATH

RUN python3 -m venv /app/app/venv

RUN . /app/app/venv/bin/activate

RUN apt-get install -y wget \
    && wget https://github.com/mozilla/geckodriver/releases/download/v0.34.0/geckodriver-v0.34.0-linux-aarch64.tar.gz \
    && tar -xvzf geckodriver* -C /app/app/venv/bin/ \
    && chmod +x /app/app/venv/bin/geckodriver

RUN python3 -m pip install poetry selenium

RUN poetry config virtualenvs.create false --local && poetry install --no-root

ENV PYTHONPATH /app:$PYTHONPATH

RUN geckodriver --version

CMD [ "python3", "/app/app/main.py" ]