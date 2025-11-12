# ============================
# Dockerfile para main.py (FastAPI + Uvicorn)
# ============================
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8

# Pacotes de sistema necessários para compilar lxml/ReportLab/Pillow e fontes
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libxml2-dev \
    libxslt1-dev \
    zlib1g-dev \
    libjpeg-dev \
    libfreetype6-dev \
    fonts-dejavu-core \
    ca-certificates \
  && rm -rf /var/lib/apt/lists/*

# (Hack de fontes) — seu código registra:
#   "Times-Roman" -> C:\Windows\Fonts\arial.ttf
#   "Times-Bold"  -> C:\Windows\Fonts\arialbd.ttf
# Como o container é Linux, criamos esse caminho literal
# e copiamos DejaVuSans como se fosse Arial para garantir Unicode.
RUN mkdir -p 'C:\Windows\Fonts' \
 && cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf 'C:\Windows\Fonts/arial.ttf' \
 && cp /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf 'C:\Windows\Fonts/arialbd.ttf' \
 && cp /usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf 'C:\Windows\Fonts/ariali.ttf' || true \
 && cp /usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf 'C:\Windows\Fonts/arialbi.ttf' || true

WORKDIR /app

# Instala dependências Python (o seu main.py usa todas abaixo)
# Se preferir, troque por requirements.txt e faça COPY requirements.txt .
RUN pip install --no-cache-dir \
      "fastapi" \
      "uvicorn[standard]" \
      "brazilfiscalreport" \
      "reportlab" \
      "pillow" \
      "qrcode" \
      "lxml" \
      "nfelib" \
      "erpbrasil.edoc" \
      "python-multipart"

# Copia a aplicação
COPY main.py /app/main.py

EXPOSE 8001

# Comando padrão — pode remover --reload em produção
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
