# main.py
# FastAPI para gerar DANFE em PDF a partir de XML de NF-e
# - /danfe/json : recebe {"xml_b64_gzip": "<base64 (possivelmente gzip)>"}
# - /danfe/file : recebe multipart com campo 'file' (XML puro)
# - /danfe      : recebe RAW XML no corpo (Content-Type: application/xml)
# - /health     : healthcheck
#
# Requisitos (no mesmo venv):
#   pip install fastapi "uvicorn[standard]" brazilfiscalreport reportlab pillow qrcode lxml
#
# Iniciar:
#   uvicorn main:app --host 0.0.0.0 --port 8001 --reload

from fastapi import FastAPI, Body, UploadFile, File, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from pathlib import Path
from lxml import etree
import tempfile, base64, gzip, zlib, sys, os

# =========================
# 1) APP / HEALTH
# =========================
app = FastAPI()

@app.get("/health")
def health():
    return {"ok": True}

# =========================
# 2) FONTES UNICODE (Windows)
# =========================
# Substitui Times-Roman/Times-Bold por fontes TTF Unicode
# para evitar "Character '�' ... font 'times'".
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

def _register_unicode_fonts():
    # Use Arial do Windows (ajuste caminhos se necessário)
    candidates = [
        ("Times-Roman", r"C:\Windows\Fonts\arial.ttf"),
        ("Times-Bold",  r"C:\Windows\Fonts\arialbd.ttf"),
        # (Opcional) itálicas, caso a lib use:
        ("Times-Italic",     r"C:\Windows\Fonts\ariali.ttf"),
        ("Times-BoldItalic", r"C:\Windows\Fonts\arialbi.ttf"),
    ]
    for name, path in candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                print(f"[fonts] registrado {name} -> {path}", flush=True)
            except Exception as e:
                print(f"[fonts] falha ao registrar {name}={path}: {e}", flush=True)
        else:
            print(f"[fonts] arquivo não encontrado: {path}", flush=True)

_register_unicode_fonts()

# =========================
# 3) HELPERS
# =========================
def decode_b64_gzip(b64_text: str) -> bytes:
    raw = base64.b64decode((b64_text or "").encode(), validate=False)
    # tenta gunzip -> unzip -> direto
    for fn in (gzip.decompress, lambda x: zlib.decompress(x, wbits=16 + zlib.MAX_WBITS)):
        try:
            return fn(raw)
        except Exception:
            pass
    return raw

def xml_root_info(xml_bytes: bytes) -> str:
    try:
        parser = etree.XMLParser(recover=True, huge_tree=True)
        root = etree.fromstring(xml_bytes, parser=parser)
        tag = root.tag
        sample = xml_bytes[:200].decode("utf-8", errors="replace").replace("\n"," ")
        return f"root={tag} sample={sample}"
    except Exception as e:
        return f"parse_error={e} sample={xml_bytes[:120].decode('utf-8', errors='replace')}"

# =========================
# 4) ENGINES DE DANFE
# =========================
def danfe_brazilfiscalreport(xml_bytes: bytes):
    try:
        from brazilfiscalreport.danfe import Danfe
    except Exception as e:
        return False, None, f"[brazilfiscalreport import] {e}"
    try:
        d = Danfe(xml_bytes.decode("utf-8", errors="replace"))
        if hasattr(d, "to_pdf"):
            return True, d.to_pdf(), "brazilfiscalreport.to_pdf"
        if hasattr(d, "render_pdf"):
            return True, d.render_pdf(), "brazilfiscalreport.render_pdf"
        for m in ("output", "export_pdf"):
            if hasattr(d, m):
                with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                    getattr(d, m)(tmp.name)
                    pdf = Path(tmp.name).read_bytes()
                return True, pdf, f"brazilfiscalreport.{m}"
        return False, None, "brazilfiscalreport: nenhum método conhecido"
    except Exception as e:
        return False, None, f"[brazilfiscalreport exec] {e}"

def danfe_erpbrasil(xml_bytes: bytes):
    # Atenção: erpbrasil no Windows costuma falhar por depender de 'sh' (Linux/macOS).
    try:
        from nfelib.nfe.bindings.v4_0.proc_nfe_v4_00 import NfeProc
        from erpbrasil.edoc.pdf import danfe as _engine  # carrega engine
    except Exception as e:
        return False, None, f"[erpbrasil import] {e}"
    try:
        xml_txt = xml_bytes.decode("utf-8", errors="replace")
        nfe_proc = NfeProc.from_string(xml_txt)
        if hasattr(nfe_proc, "to_pdf"):
            return True, nfe_proc.to_pdf(engine="erpbrasil.edoc.pdf"), "erpbrasil.nfeProc.to_pdf"
        return False, None, "erpbrasil: to_pdf ausente no nfeProc"
    except Exception as e:
        # tenta quando vier só <NFe>
        try:
            from nfelib.nfe.bindings.v4_0.nfe_v4_00 import NFe
            xml_txt = xml_bytes.decode("utf-8", errors="replace")
            nfe = NFe.from_string(xml_txt)
            if hasattr(nfe, "to_pdf"):
                return True, nfe.to_pdf(engine="erpbrasil.edoc.pdf"), "erpbrasil.NFe.to_pdf"
            return False, None, "erpbrasil: to_pdf ausente no NFe"
        except Exception as e2:
            return False, None, f"[erpbrasil exec] {e} | fallback NFe: {e2}"

def generate_pdf(xml_bytes: bytes):
    # log de diagnóstico
    print("[XML] ", xml_root_info(xml_bytes), file=sys.stderr, flush=True)

    ok, pdf, msg = danfe_brazilfiscalreport(xml_bytes)
    print("[BF]  ", ok, msg, file=sys.stderr, flush=True)
    if ok and pdf:
        return True, pdf, msg

    ok2, pdf2, msg2 = danfe_erpbrasil(xml_bytes)
    print("[ERP] ", ok2, msg2, file=sys.stderr, flush=True)
    if ok2 and pdf2:
        return True, pdf2, msg2

    return False, None, f"{msg} | {msg2}"

# =========================
# 5) MODELOS E ROTAS
# =========================
class DanfePayload(BaseModel):
    xml_b64_gzip: str  # XML em base64 (pode estar gzip)

@app.post("/danfe/json", response_class=StreamingResponse)
async def danfe_json(payload: DanfePayload):
    try:
        xml = decode_b64_gzip(payload.xml_b64_gzip)
        ok, pdf, msg = generate_pdf(xml)
        if ok and pdf:
            return StreamingResponse(iter([pdf]), media_type="application/pdf",
                                     headers={"Content-Disposition": "inline; filename=danfe.pdf"})
        return Response(f"Erro DANFE: {msg}", status_code=500)
    except Exception:
        import traceback
        traceback.print_exc()
        return Response("Erro interno no /danfe/json", status_code=500)

@app.post("/danfe/file", response_class=StreamingResponse)
async def danfe_file(file: UploadFile = File(...)):
    try:
        xml = await file.read()
        ok, pdf, msg = generate_pdf(xml)
        if ok and pdf:
            return StreamingResponse(iter([pdf]), media_type="application/pdf",
                                     headers={"Content-Disposition": "inline; filename=danfe.pdf"})
        return Response(f"Erro DANFE: {msg}", status_code=500)
    except Exception:
        import traceback
        traceback.print_exc()
        return Response("Erro interno no /danfe/file", status_code=500)

@app.post("/danfe", response_class=StreamingResponse)
async def danfe_raw(xml_bytes: bytes = Body(..., media_type="application/xml")):
    try:
        ok, pdf, msg = generate_pdf(xml_bytes)
        if ok and pdf:
            return StreamingResponse(iter([pdf]), media_type="application/pdf",
                                     headers={"Content-Disposition": "inline; filename=danfe.pdf"})
        return Response(f"Erro DANFE: {msg}", status_code=500)
    except Exception:
        import traceback
        traceback.print_exc()
        return Response("Erro interno no /danfe", status_code=500)
