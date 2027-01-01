FROM python:3.13-slim

# Auction days follow New York time, so "today" has to as well.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/New_York \
    AUCTIONS_DATA_DIR=/data

WORKDIR /app

# Install the packages first, so a code change doesn't download them again.
COPY pyproject.toml .
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies'], sep='\n')" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

# Editable, because the code looks for data/sample next to its own source folder.
COPY . .
RUN pip install --no-cache-dir --no-deps -e .

# Run without root rights. Only /data can be written to.
RUN useradd --create-home auctions \
    && mkdir /data \
    && chown auctions /data
USER auctions
VOLUME /data

EXPOSE 8000 8501

CMD ["auctions", "serve", "--host", "0.0.0.0"]
