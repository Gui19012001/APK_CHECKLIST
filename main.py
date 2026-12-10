# APK CHECKLIST DE REVISÃO - MANGA / PNM / MOLA / EIXO
# Mantém a lógica do Streamlit: busca apontamentos do dia por linha, remove os já revisados,
# mostra pendentes em ordem e salva o checklist no Supabase.

import os
import json
import hashlib
import re
import time
import threading
import datetime
from pathlib import Path
from datetime import timezone, timedelta

import requests
from requests.auth import HTTPBasicAuth

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.utils import platform
from kivy.graphics import Color, RoundedRectangle, Line
from kivy.graphics.texture import Texture
from kivy.core.text import Label as CoreLabel
from kivy.metrics import dp
from kivy.properties import StringProperty, BooleanProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.popup import Popup
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.scatter import Scatter

try:
    from kivy.uix.camera import Camera
except Exception:
    Camera = None

try:
    # Plyer abre a câmera nativa do Android, mantendo melhor qualidade do sensor.
    from plyer import camera as native_camera
except Exception:
    native_camera = None

BG_APP = (1, 1, 1, 1)
CARD_BG = (1, 1, 1, 1)
CARD_BORDER = (0.83, 0.88, 0.95, 1)
HEADER_TOP = (0.03, 0.14, 0.34, 1)
HEADER_BOTTOM = (0.10, 0.31, 0.61, 1)
FIELD_TOP = (0.05, 0.20, 0.44, 1)
FIELD_BOTTOM = (0.09, 0.30, 0.58, 1)
FIELD_BORDER = (0.18, 0.41, 0.74, 1)
BUTTON_TOP = (0.03, 0.14, 0.34, 1)
BUTTON_BOTTOM = (0.10, 0.31, 0.61, 1)
BUTTON_SECONDARY_TOP = (0.29, 0.35, 0.48, 1)
BUTTON_SECONDARY_BOTTOM = (0.21, 0.26, 0.38, 1)
TEXT_DARK = (0.09, 0.14, 0.22, 1)
TEXT_MUTED = (0.40, 0.47, 0.58, 1)
TEXT_LIGHT = (1, 1, 1, 1)
SUCCESS = (0.20, 0.64, 0.33, 1)
WARNING = (0.88, 0.58, 0.00, 1)
ERROR = (0.82, 0.22, 0.22, 1)
Window.clearcolor = BG_APP


def _rgba255(rgba):
    return bytes(max(0, min(255, int(round(c * 255)))) for c in rgba)


def make_vertical_gradient_texture(top_rgba, bottom_rgba):
    texture = Texture.create(size=(1, 2), colorfmt="rgba")
    buf = _rgba255(bottom_rgba) + _rgba255(top_rgba)
    texture.blit_buffer(buf, colorfmt="rgba", bufferfmt="ubyte")
    texture.wrap = "clamp_to_edge"
    texture.mag_filter = "linear"
    texture.min_filter = "linear"
    return texture


def load_simple_env(path):
    path = Path(path)
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


BASE_DIR = Path(__file__).resolve().parent
load_simple_env(BASE_DIR / "teste.env")


def produto_invertido(codigo):
    return str(codigo or "").strip().upper().endswith(("PA1", "TAF", "X71", "A1"))

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", os.getenv("SUPABASE_ANON_KEY", "")).strip()

# API oficial do apontamento TOTVS após aprovação do checklist.
# Mesma lógica do app de apontamento:
# base no teste.env -> TOTVS_API_BASE=http://200.201.240.47:8383/rest01/PY_APONTAMEN
# endpoint chamado pelo código -> {TOTVS_API_BASE}/NEW
TOTVS_API_BASE = os.getenv(
    "TOTVS_API_BASE",
    "http://200.201.240.47:8383/rest01/PY_APONTAMEN"
).strip().rstrip("/")
TOTVS_TIMEOUT = int(os.getenv("TOTVS_TIMEOUT", "150"))
TOTVS_TENANT_ID = os.getenv("TOTVS_TENANT_ID", "").strip()
# Fallback opcional para testes fora do APK. No tablet, o padrão é usar o login TOTVS da tela inicial.
TOTVS_USERNAME = os.getenv("TOTVS_USERNAME", "").strip()
TOTVS_PASSWORD = os.getenv("TOTVS_PASSWORD", "").strip()

# Tabelas novas para controle de fluxo.
TABELA_RETRABALHO_CHECKLIST = os.getenv("TABELA_RETRABALHO_CHECKLIST", "fila_retrabalho_checklist").strip()

INACTIVITY_TIMEOUT_SEC = 30 * 60
# No Android, a câmera traseira normalmente é o índice 0.
# Se em algum tablet específico inverter, altere no teste.env: CAMERA_TRASEIRA_INDEX=1
try:
    CAMERA_TRASEIRA_INDEX = int(os.getenv("CAMERA_TRASEIRA_INDEX", "0"))
except Exception:
    CAMERA_TRASEIRA_INDEX = 0

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("America/Sao_Paulo")
except Exception:
    TZ = timezone(timedelta(hours=-3))


def normalizar_texto(valor) -> str:
    return "" if valor is None else str(valor).strip()


def _normaliza_codigo(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s


def normalizar_op_totvs(valor, tamanho=11) -> str:
    """
    Mantém a OP como texto com exatamente 11 dígitos.

    Exemplos:
        9171302001   -> 09171302001
        09171302001  -> 09171302001

    A OP deve permanecer como string no JSON para preservar zeros à esquerda.
    """
    op = _normaliza_codigo(valor)
    op = re.sub(r"\s+", "", op)
    if op.isdigit() and len(op) < int(tamanho):
        op = op.zfill(int(tamanho))
    return op


def _agora_utc_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _fmt_data_local(valor):
    if not valor:
        return "-"
    try:
        dt = datetime.datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(TZ).strftime("%d/%m %H:%M")
    except Exception:
        return str(valor)


def _inicio_fim_hoje_utc():
    """
    Janela operacional da produção: 06:00 até 02:00 do dia seguinte.

    Exemplos:
    - 2026-05-04 14:00 -> 2026-05-04 06:00 até 2026-05-05 02:00
    - 2026-05-05 01:30 -> 2026-05-04 06:00 até 2026-05-05 02:00
    - 2026-05-05 03:00 -> 2026-05-05 06:00 até 2026-05-06 02:00
      (janela ainda futura, então normalmente a lista fica vazia até iniciar o turno)
    """
    agora_local = datetime.datetime.now(TZ)

    if agora_local.time() < datetime.time(2, 0):
        data_base = agora_local.date() - datetime.timedelta(days=1)
    else:
        data_base = agora_local.date()

    inicio_local = datetime.datetime.combine(data_base, datetime.time(6, 0)).replace(tzinfo=TZ)
    fim_local = datetime.datetime.combine(data_base + datetime.timedelta(days=1), datetime.time(2, 0)).replace(tzinfo=TZ)

    return (
        inicio_local.astimezone(datetime.timezone.utc).isoformat(),
        fim_local.astimezone(datetime.timezone.utc).isoformat(),
    )

def status_emoji_para_texto(emoji):
    return {"✅": "Conforme", "❌": "Não Conforme", "🟡": "N/A"}.get(emoji, "")


def validar_medicao_numerica(valor) -> bool:
    """Aceita cota numérica digitada com vírgula ou ponto decimal."""
    txt = normalizar_texto(valor)
    if not txt:
        return False
    txt = txt.replace(",", ".")
    txt = re.sub(r"\s+", "", txt)
    return bool(re.fullmatch(r"\d+(?:\.\d+)?", txt))


def garantir_permissao_camera_android(callback=None):
    try:
        from android.permissions import request_permissions, Permission
        perms = [Permission.CAMERA, Permission.WRITE_EXTERNAL_STORAGE, Permission.READ_EXTERNAL_STORAGE]
        try:
            if hasattr(Permission, "READ_MEDIA_IMAGES"):
                perms.append(Permission.READ_MEDIA_IMAGES)
        except Exception:
            pass
        if callback:
            request_permissions(perms, callback)
        else:
            request_permissions(perms)
    except Exception:
        if callback:
            try:
                callback([], [])
            except Exception:
                pass


def _app_config_file():
    try:
        app = App.get_running_app()
        base = Path(getattr(app, "user_data_dir", str(BASE_DIR)))
    except Exception:
        base = BASE_DIR
    base.mkdir(parents=True, exist_ok=True)
    return base / "checklist_config.json"


def carregar_config_local():
    cfg = {}
    try:
        path = _app_config_file()
        if path.exists():
            cfg = json.loads(path.read_text(encoding="utf-8")) or {}
    except Exception:
        cfg = {}
    return cfg


def salvar_config_local(cfg):
    try:
        path = _app_config_file()
        path.write_text(json.dumps(cfg or {}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def pasta_base_documentos():
    app = App.get_running_app()
    pasta = _normaliza_codigo(getattr(app, "pasta_padrao", ""))
    if pasta:
        try:
            base = Path(pasta).expanduser()
            base.mkdir(parents=True, exist_ok=True)
            return base
        except Exception:
            pass

    # Android: usa uma pasta pública padrão para facilitar acesso e permitir câmera nativa.
    # Caso o Android bloqueie o acesso público por política de armazenamento, cai para user_data_dir.
    if platform == "android":
        try:
            from android.storage import primary_external_storage_path
            base = Path(primary_external_storage_path()) / "Documents" / "Checklists"
            base.mkdir(parents=True, exist_ok=True)
            return base
        except Exception:
            pass

    base = Path(getattr(app, "user_data_dir", str(BASE_DIR))) / "checklists_fotos"
    base.mkdir(parents=True, exist_ok=True)
    return base

def pasta_fotos_local(item_apontamento):
    base = pasta_base_documentos()
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper() or "NA"
    serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "NA"
    pasta = base / tipo / serie
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def pasta_fotos_privada_app(item_apontamento):
    """
    Pasta interna do app para foto usada no PDF.

    No Android, fotos tiradas pela camera nativa em /storage/emulated/0/Documents
    podem ficar visiveis no explorador, mas bloqueadas para leitura pelo proprio app
    na hora de montar o PDF. Esta pasta fica dentro do armazenamento do app e garante
    que a imagem consiga ser reaberta pelo Pillow durante a geracao do PDF.
    """
    try:
        app = App.get_running_app()
        base = Path(getattr(app, "user_data_dir", str(BASE_DIR))) / "checklists_fotos_pdf"
    except Exception:
        base = BASE_DIR / "checklists_fotos_pdf"
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper() or "NA"
    serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "NA"
    pasta = base / tipo / serie
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def pasta_fotos_camera_nativa_segura(item_apontamento):
    """
    Pasta segura para a câmera NATIVA do tablet salvar a foto.

    A câmera do tablet precisa gravar em um local acessível para ela, mas o PDF
    precisa conseguir reabrir a imagem depois. Por isso, no Android usamos a pasta
    externa específica do próprio app:

        /storage/emulated/0/Android/data/<pacote>/files/ChecklistsFotosPdf

    Essa pasta evita o erro Permission denied visto quando a foto fica em
    /storage/emulated/0/Documents/Checklists.
    """
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper() or "NA"
    serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "NA"

    if platform == "android":
        try:
            from android.storage import primary_external_storage_path
            pacote = "org.kivy.checklist"
            try:
                from jnius import autoclass
                PythonActivity = autoclass("org.kivy.android.PythonActivity")
                pacote = str(PythonActivity.mActivity.getPackageName()) or pacote
            except Exception:
                pass

            base = (
                Path(primary_external_storage_path())
                / "Android"
                / "data"
                / pacote
                / "files"
                / "ChecklistsFotosPdf"
            )
            pasta = base / tipo / serie
            pasta.mkdir(parents=True, exist_ok=True)
            return pasta
        except Exception:
            return pasta_fotos_privada_app(item_apontamento)

    return pasta_fotos_local(item_apontamento)


def _arquivo_liberado_para_leitura(caminho):
    try:
        caminho = Path(caminho)
        if not caminho.exists() or caminho.stat().st_size <= 0:
            return False
        with caminho.open("rb") as f:
            f.read(8)
        return True
    except Exception:
        return False


def salvar_foto_para_pdf(img, item_apontamento):
    """
    Salva a foto da camera interna do app em um local que o gerador de PDF consegue ler.
    No Android, prioriza a pasta privada do app para eliminar erro Permission denied
    na anexagem da imagem ao PDF.
    """
    nome = nome_foto_local(item_apontamento)
    destinos = []

    if platform == "android":
        destinos.append(pasta_fotos_privada_app(item_apontamento))

    destinos.append(pasta_fotos_local(item_apontamento))

    ultimo_erro = None
    usados = set()
    for pasta in destinos:
        try:
            pasta = Path(pasta)
            if str(pasta) in usados:
                continue
            usados.add(str(pasta))
            pasta.mkdir(parents=True, exist_ok=True)
            arquivo = pasta / nome
            img.save(str(arquivo), format="JPEG", quality=95)
            if _arquivo_liberado_para_leitura(arquivo):
                return arquivo
            ultimo_erro = RuntimeError(f"Arquivo salvo, mas sem permissao de leitura: {arquivo}")
        except Exception as e:
            ultimo_erro = e

    raise RuntimeError(f"Nao foi possivel salvar uma foto legivel para o PDF. Detalhe: {ultimo_erro}")


def nome_foto_local(item_apontamento):
    op = normalizar_op_totvs(item_apontamento.get("op")) or "NA"
    serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "NA"
    ts = datetime.datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
    return f"{serie}__OP{op}__vista_superior__{ts}.jpg"

def nome_pdf_local(item_apontamento):
    op = normalizar_op_totvs(item_apontamento.get("op")) or "NA"
    serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "NA"
    ts = datetime.datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
    return f"checklist_{serie}__OP{op}__{ts}.pdf"


def resposta_para_texto(valor):
    return {
        "✅": "Conforme",
        "❌": "Não Conforme",
        "🟡": "N/A",
        "Conforme": "Conforme",
        "Não Conforme": "Não Conforme",
        "N/A": "N/A",
    }.get(valor, _normaliza_codigo(valor) or "-")


def _limpar_texto_pdf(txt):
    """Evita caracteres que algumas fontes do FPDF não aceitam bem."""
    txt = str(txt or "")
    return (
        txt.replace("✅", "Conforme")
        .replace("❌", "Nao Conforme")
        .replace("🟡", "N/A")
        .replace("–", "-")
        .replace("—", "-")
        .replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .replace("ç", "c")
        .replace("Ç", "C")
        .replace("ã", "a")
        .replace("Ã", "A")
        .replace("õ", "o")
        .replace("Õ", "O")
        .replace("á", "a")
        .replace("Á", "A")
        .replace("à", "a")
        .replace("À", "A")
        .replace("â", "a")
        .replace("Â", "A")
        .replace("é", "e")
        .replace("É", "E")
        .replace("ê", "e")
        .replace("Ê", "E")
        .replace("í", "i")
        .replace("Í", "I")
        .replace("ó", "o")
        .replace("Ó", "O")
        .replace("ô", "o")
        .replace("Ô", "O")
        .replace("ú", "u")
        .replace("Ú", "U")
    )


def _pdf_cell_text(pdf, w, h, txt, border=1, align="L", fill=False):
    txt = _limpar_texto_pdf(txt)
    try:
        pdf.cell(w, h, txt, border=border, align=align, fill=fill)
    except Exception:
        pdf.cell(w, h, txt.encode("latin-1", "ignore").decode("latin-1"), border=border, align=align, fill=fill)


def _pdf_multicell_row(pdf, cols, widths, line_h=5):
    """
    Escreve uma linha com multi_cell mantendo bordas alinhadas.
    cols = textos; widths = larguras em mm.
    """
    x0 = pdf.get_x()
    y0 = pdf.get_y()

    # calcula altura aproximada pela maior quantidade de linhas após quebra simples
    line_counts = []
    for txt, w in zip(cols, widths):
        txt = _limpar_texto_pdf(txt)
        max_chars = max(8, int(w / 2.2))
        linhas = 1
        for parte in txt.split("\n"):
            linhas += max(0, (len(parte) - 1) // max_chars)
        line_counts.append(max(1, linhas))
    row_h = max(line_h * max(line_counts), 8)

    for txt, w in zip(cols, widths):
        x = pdf.get_x()
        y = pdf.get_y()
        pdf.rect(x, y, w, row_h)
        pdf.multi_cell(w, line_h, _limpar_texto_pdf(txt), border=0)
        pdf.set_xy(x + w, y)

    pdf.set_xy(x0, y0 + row_h)


def _safe_import_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
        return Image, ImageDraw, ImageFont, ImageOps
    except Exception as e:
        raise RuntimeError(
            "Biblioteca Pillow não encontrada. Adicione pillow no requirements do buildozer.spec. "
            f"Erro original: {e}"
        )


def _font_default(size=18, bold=False):
    """
    Usa fonte padrão do Pillow para evitar dependência de fontes externas no Android.
    Mantém o PDF funcional sem reportlab/fpdf2/fontTools.
    """
    Image, ImageDraw, ImageFont, ImageOps = _safe_import_pillow()
    candidatos = []
    if os.name == "nt":
        candidatos += [
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibrib.ttf" if bold else "C:/Windows/Fonts/calibri.ttf",
        ]
    candidatos += [
        "/system/fonts/Roboto-Bold.ttf" if bold else "/system/fonts/Roboto-Regular.ttf",
        "/system/fonts/DroidSans-Bold.ttf" if bold else "/system/fonts/DroidSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for caminho in candidatos:
        try:
            if caminho and Path(caminho).exists():
                return ImageFont.truetype(caminho, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def _draw_text_box(draw, xy, text, font, fill=(17, 24, 39), max_width=600, line_spacing=4):
    """Desenha texto com quebra automática. Retorna a próxima posição Y."""
    x, y = xy
    text = _limpar_texto_pdf(text)
    words = text.split()
    lines = []
    atual = ""
    for word in words:
        teste = (atual + " " + word).strip()
        try:
            largura = draw.textbbox((0, 0), teste, font=font)[2]
        except Exception:
            largura = len(teste) * 8
        if largura <= max_width or not atual:
            atual = teste
        else:
            lines.append(atual)
            atual = word
    if atual:
        lines.append(atual)
    if not lines:
        lines = [""]
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        try:
            h = draw.textbbox((x, y), line, font=font)[3] - draw.textbbox((x, y), line, font=font)[1]
        except Exception:
            h = 16
        y += h + line_spacing
    return y


def _medir_texto_quebrado(draw, text, font, max_width, line_spacing=4):
    text = _limpar_texto_pdf(text)
    words = text.split()
    lines = []
    atual = ""
    for word in words:
        teste = (atual + " " + word).strip()
        try:
            largura = draw.textbbox((0, 0), teste, font=font)[2]
        except Exception:
            largura = len(teste) * 8
        if largura <= max_width or not atual:
            atual = teste
        else:
            lines.append(atual)
            atual = word
    if atual:
        lines.append(atual)
    if not lines:
        lines = [""]
    altura = 0
    for line in lines:
        try:
            bbox = draw.textbbox((0, 0), line, font=font)
            h = bbox[3] - bbox[1]
        except Exception:
            h = 16
        altura += h + line_spacing
    return max(altura, 22), lines


def gerar_pdf_checklist_local(item_apontamento, respostas, complementos, usuario, foto_path=""):
    """
    Gera um PDF local na mesma pasta da foto usando somente Pillow.

    Motivo: evita ReportLab e FPDF2 no Android, removendo erros de compilação/runtime
    como fontTools ausente. No buildozer.spec, basta manter pillow.
    """
    Image, ImageDraw, ImageFont, ImageOps = _safe_import_pillow()

    numero_serie = _normaliza_codigo(item_apontamento.get("numero_serie")) or "-"
    op = normalizar_op_totvs(item_apontamento.get("op")) or "-"
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper() or "-"
    data_apontamento = _fmt_data_local(item_apontamento.get("data_hora"))
    data_inspecao = datetime.datetime.now(TZ).strftime("%d/%m/%Y %H:%M:%S")

    pasta = pasta_fotos_local(item_apontamento)
    pdf_path = pasta / nome_pdf_local(item_apontamento)

    W, H = 1240, 1754  # A4 aproximado em 150 DPI
    margem = 70
    header_blue = (11, 45, 92)
    border = (203, 213, 225)
    light = (243, 246, 250)
    text_color = (17, 24, 39)
    green = (31, 157, 85)
    red = (217, 48, 37)
    amber = (183, 121, 31)

    font_title = _font_default(34, bold=True)
    font_head = _font_default(20, bold=True)
    font_normal = _font_default(18, bold=False)
    font_small = _font_default(15, bold=False)
    font_bold = _font_default(18, bold=True)

    pages = []

    def nova_pagina(com_cabecalho=False):
        img = Image.new("RGB", (W, H), "white")
        draw = ImageDraw.Draw(img)
        y = margem
        if com_cabecalho:
            draw.rounded_rectangle((margem, y, W - margem, y + 82), radius=18, fill=header_blue)
            draw.text((margem + 24, y + 22), _limpar_texto_pdf(f"Checklist de Revisão - {tipo}"), font=font_title, fill="white")
            y += 112
        pages.append(img)
        return img, draw, y

    img, draw, y = nova_pagina(com_cabecalho=True)

    # Resumo
    resumo = [
        ("Serie", numero_serie, "OP", op),
        ("Tipo", tipo, "Revisor", _normaliza_codigo(usuario) or "Operador_Logado"),
        ("Revisao", data_inspecao, "Apontamento", data_apontamento),
    ]
    colx = [margem, margem + 170, margem + 510, margem + 690]
    colw = [170, 340, 180, W - margem - (margem + 690)]
    row_h = 46
    for a, b, c, d in resumo:
        draw.rectangle((margem, y, W - margem, y + row_h), fill=light, outline=border)
        draw.line((colx[1], y, colx[1], y + row_h), fill=border, width=1)
        draw.line((colx[2], y, colx[2], y + row_h), fill=border, width=1)
        draw.line((colx[3], y, colx[3], y + row_h), fill=border, width=1)
        draw.text((colx[0] + 10, y + 12), _limpar_texto_pdf(a), font=font_bold, fill=text_color)
        draw.text((colx[1] + 10, y + 12), _limpar_texto_pdf(b), font=font_normal, fill=text_color)
        draw.text((colx[2] + 10, y + 12), _limpar_texto_pdf(c), font=font_bold, fill=text_color)
        draw.text((colx[3] + 10, y + 12), _limpar_texto_pdf(d), font=font_normal, fill=text_color)
        y += row_h
    y += 30

    # Cabeçalho da tabela
    widths = [55, 650, 190, 205]
    xs = [margem]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)

    def desenhar_cab_tabela(draw, y):
        draw.rectangle((margem, y, W - margem, y + 46), fill=header_blue)
        heads = ["#", "Item revisado", "Resposta", "Complemento"]
        for i, head in enumerate(heads):
            draw.text((xs[i] + 10, y + 13), _limpar_texto_pdf(head), font=font_bold, fill="white")
            if i > 0:
                draw.line((xs[i], y, xs[i], y + 46), fill=(255, 255, 255), width=1)
        return y + 46

    y = desenhar_cab_tabela(draw, y)

    def desenhar_linha_tabela(numero, item_txt, resposta_txt, complemento_txt):
        nonlocal img, draw, y
        h1, _ = _medir_texto_quebrado(draw, item_txt, font_small, widths[1] - 20, line_spacing=3)
        h2, _ = _medir_texto_quebrado(draw, complemento_txt, font_small, widths[3] - 20, line_spacing=3)
        linha_h = max(52, h1 + 18, h2 + 18)

        if y + linha_h > H - 150:
            img, draw, y = nova_pagina(com_cabecalho=True)
            y = desenhar_cab_tabela(draw, y)

        draw.rectangle((margem, y, W - margem, y + linha_h), fill="white", outline=border)
        for x in xs[1:]:
            draw.line((x, y, x, y + linha_h), fill=border, width=1)

        draw.text((xs[0] + 18, y + 16), str(numero), font=font_normal, fill=text_color)
        _draw_text_box(draw, (xs[1] + 10, y + 10), item_txt, font_small, fill=text_color, max_width=widths[1] - 20, line_spacing=3)

        resp_color = text_color
        if resposta_txt == "Conforme":
            resp_color = green
        elif resposta_txt == "Não Conforme" or resposta_txt == "Nao Conforme":
            resp_color = red
        elif resposta_txt == "N/A":
            resp_color = amber
        draw.text((xs[2] + 10, y + 16), _limpar_texto_pdf(resposta_txt), font=font_bold, fill=resp_color)
        _draw_text_box(draw, (xs[3] + 10, y + 10), complemento_txt, font_small, fill=text_color, max_width=widths[3] - 20, line_spacing=3)
        y += linha_h

    if is_eixo(tipo):
        rastreio_esq = normalizar_texto(complementos.get("RASTREIO_ESQ", "")) or "-"
        rastreio_dir = normalizar_texto(complementos.get("RASTREIO_DIR", "")) or "-"
        desenhar_linha_tabela("R", "RASTREIO_CUBO", "Informado", f"E:{rastreio_esq} / D:{rastreio_dir}")

    perguntas = perguntas_por_tipo(tipo)
    for idx, pergunta in enumerate(perguntas, start=1):
        resposta = resposta_para_texto(respostas.get(idx))
        comp = normalizar_texto(complementos.get(idx, "")) or "-"
        desenhar_linha_tabela(idx, pergunta, resposta, comp)

    y += 34

    # Torques da montagem: somente medições efetivamente registradas.
    # A consulta usa o ID, a OP e a série do checklist, sem reaproveitar dados de outra peça.
    if is_mola(tipo):
        rows_torque = supabase_get("apontamentos_mola", {
            "select": "id,numero_serie,op,dados_torque,torque_realizado_em",
            "id": f"eq.{item_apontamento.get('id')}", "limit": "2"})
        if (len(rows_torque) != 1
                or _normaliza_codigo(rows_torque[0].get("numero_serie")) != numero_serie
                or normalizar_op_totvs(rows_torque[0].get("op")) != op):
            raise RuntimeError("Não foi possível validar os dados de torque da peça para o PDF.")
        registro = rows_torque[0]
        dados_torque = registro.get("dados_torque")
        pontos = dados_torque.get("pontos", {}) if isinstance(dados_torque, dict) else {}
        medidos = []
        if isinstance(pontos, dict):
            for nome, ponto in sorted(pontos.items()):
                if not isinstance(ponto, dict):
                    continue
                valor = ponto.get("torque")
                if valor is None or isinstance(valor, bool) or not str(valor).strip():
                    continue
                try:
                    numero = float(str(valor).replace(",", "."))
                    if not __import__("math").isfinite(numero):
                        continue
                except (TypeError, ValueError):
                    continue
                medidos.append((nome, ponto))
        if medidos:
            tw = [120, 250, 220, 250, 260]
            tx = [margem]
            for largura in tw[:-1]:
                tx.append(tx[-1]+largura)
            def cab_torque(draw, y):
                draw.text((margem,y), "TORQUES REGISTRADOS NA MONTAGEM", font=font_head, fill=text_color)
                y += 34
                if registro.get("torque_realizado_em"):
                    draw.text((margem,y), _limpar_texto_pdf("Registro: "+_fmt_data_local(registro["torque_realizado_em"])), font=font_small, fill=text_color)
                    y += 30
                draw.rectangle((margem,y,W-margem,y+42),fill=header_blue)
                for x, titulo in zip(tx, ("Ponto","Torque registrado","Pset","Angulo","Status registrado")):
                    draw.text((x+8,y+12),titulo,font=font_small,fill="white")
                return y+42
            if y+170>H-150:
                img,draw,y=nova_pagina(com_cabecalho=True)
            y=cab_torque(draw,y)
            for nome,ponto in medidos:
                valores=[nome,ponto.get("torque"),ponto.get("pset"),ponto.get("angulo"),ponto.get("status")]
                valores=[str(v) if v is not None and str(v).strip() else "-" for v in valores]
                altura=max(46,max(_medir_texto_quebrado(draw,v,font_small,w-16,line_spacing=3)[0]+16 for v,w in zip(valores,tw)))
                if y+altura>H-150:
                    img,draw,y=nova_pagina(com_cabecalho=True)
                    y=cab_torque(draw,y)
                draw.rectangle((margem,y,W-margem,y+altura),fill="white",outline=border)
                for x,w,v in zip(tx,tw,valores):
                    draw.line((x,y,x,y+altura),fill=border,width=1)
                    _draw_text_box(draw,(x+8,y+8),v,font_small,fill=text_color,max_width=w-16,line_spacing=3)
                y+=altura
            y+=30

    # Foto
    if y + 80 > H - margem:
        img, draw, y = nova_pagina(com_cabecalho=True)
    draw.text((margem, y), "Foto - vista superior", font=font_head, fill=text_color)
    y += 38

    if foto_path and Path(foto_path).exists():
        try:
            foto = Image.open(foto_path).convert("RGB")
            foto = ImageOps.exif_transpose(foto)
            max_w = W - 2 * margem
            max_h = H - y - 150
            if max_h < 420:
                img, draw, y = nova_pagina(com_cabecalho=True)
                draw.text((margem, y), "Foto - vista superior", font=font_head, fill=text_color)
                y += 38
                max_h = H - y - 150
            foto.thumbnail((max_w, max_h))
            x_foto = margem + (max_w - foto.width) // 2
            draw.rectangle((x_foto - 4, y - 4, x_foto + foto.width + 4, y + foto.height + 4), outline=border, width=2)
            img.paste(foto, (x_foto, y))
            y += foto.height + 30
        except Exception as e:
            y = _draw_text_box(draw, (margem, y), f"Nao foi possivel inserir a foto no PDF: {e}", font_normal, fill=red, max_width=W - 2 * margem)
    else:
        y = _draw_text_box(draw, (margem, y), "Foto: nenhuma foto local anexada no momento do salvamento.", font_normal, fill=text_color, max_width=W - 2 * margem)

    if y + 80 > H - margem:
        img, draw, y = nova_pagina(com_cabecalho=False)
    _draw_text_box(draw, (margem, y), f"Arquivo gerado localmente em: {pdf_path}", font_small, fill=(75, 85, 99), max_width=W - 2 * margem)

    if not pages:
        raise RuntimeError("Falha ao criar páginas do PDF.")
    pages[0].save(str(pdf_path), "PDF", resolution=100.0, save_all=True, append_images=pages[1:])
    return str(pdf_path)


def supabase_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def supabase_url(table_name: str) -> str:
    return f"{SUPABASE_URL}/rest/v1/{table_name}"


def supabase_get(table_name: str, params: dict):
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_KEY não encontrados no teste.env")
    resp = requests.get(supabase_url(table_name), headers=supabase_headers(), params=params, timeout=25)
    if not (200 <= resp.status_code < 300):
        raise RuntimeError(f"GET {table_name} -> HTTP {resp.status_code} | {resp.text}")
    return resp.json()


def _sem_limit_offset(params):
    return [(k, v) for k, v in list(params or []) if k not in {"limit", "offset"}]


def supabase_get_all(table_name: str, params, page_size=1000, max_pages=80):
    """
    Busca paginada no PostgREST/Supabase.

    Motivo: cada checklist salva várias linhas. Quando a busca vinha limitada,
    os primeiros checklists do turno podiam ficar fora do retorno e voltavam
    a aparecer como PENDENTE mesmo já estando salvos.
    """
    todos = []
    base_params = _sem_limit_offset(params)

    for page in range(max_pages):
        offset = page * page_size
        page_params = list(base_params) + [("limit", str(page_size)), ("offset", str(offset))]
        dados = supabase_get(table_name, page_params)
        if not dados:
            break
        todos.extend(dados)
        if len(dados) < page_size:
            break

    return todos

def supabase_post(table_name: str, payload):
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_KEY não encontrados no teste.env")
    headers = supabase_headers().copy()
    headers["Prefer"] = "return=representation"
    resp = requests.post(
        supabase_url(table_name),
        headers=headers,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        timeout=25,
    )
    if not (200 <= resp.status_code < 300):
        raise RuntimeError(f"POST {table_name} -> HTTP {resp.status_code} | {resp.text}")
    try:
        return resp.json()
    except Exception:
        return []



def supabase_patch(table_name: str, params: dict, payload: dict):
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_KEY não encontrados no teste.env")
    headers = supabase_headers().copy()
    headers["Prefer"] = "return=representation"
    resp = requests.patch(
        supabase_url(table_name),
        headers=headers,
        params=params,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        timeout=25,
    )
    if not (200 <= resp.status_code < 300):
        raise RuntimeError(f"PATCH {table_name} -> HTTP {resp.status_code} | {resp.text}")
    try:
        return resp.json()
    except Exception:
        return []


def _data_base_operacional():
    """Data-base da janela operacional. Antes das 02:00 ainda pertence ao dia anterior."""
    agora_local = datetime.datetime.now(TZ)
    if agora_local.time() < datetime.time(2, 0):
        return agora_local.date() - datetime.timedelta(days=1)
    return agora_local.date()


def _janela_operacional_utc_por_data_base(data_base):
    inicio_local = datetime.datetime.combine(data_base, datetime.time(6, 0)).replace(tzinfo=TZ)
    fim_local = datetime.datetime.combine(data_base + datetime.timedelta(days=1), datetime.time(2, 0)).replace(tzinfo=TZ)
    return (
        inicio_local.astimezone(datetime.timezone.utc).isoformat(),
        fim_local.astimezone(datetime.timezone.utc).isoformat(),
    )


def _parse_data_operacional(valor):
    """Converte a data do filtro para ``date``. Aceita DD/MM/AAAA e AAAA-MM-DD."""
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor

    txt = normalizar_texto(valor)
    if not txt:
        raise ValueError("Informe a data no formato DD/MM/AAAA.")

    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d%m%Y"):
        try:
            return datetime.datetime.strptime(txt, formato).date()
        except ValueError:
            continue

    raise ValueError("Data inválida. Use o formato DD/MM/AAAA.")


def _fmt_data_operacional(data_base):
    return _parse_data_operacional(data_base).strftime("%d/%m/%Y")


def _inicio_fim_pendentes_antigos_utc(dias=5):
    """
    Janela dos pendentes antigos:
    - ignora tudo que é da janela de HOJE;
    - busca os últimos 5 dias anteriores.
    """
    data_base = _data_base_operacional()
    inicio_local = datetime.datetime.combine(data_base - datetime.timedelta(days=int(dias)), datetime.time(6, 0)).replace(tzinfo=TZ)
    fim_local = datetime.datetime.combine(data_base, datetime.time(6, 0)).replace(tzinfo=TZ)
    return (
        inicio_local.astimezone(datetime.timezone.utc).isoformat(),
        fim_local.astimezone(datetime.timezone.utc).isoformat(),
    )


def headers_totvs():
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if TOTVS_TENANT_ID:
        headers["tenantId"] = TOTVS_TENANT_ID
    return headers


def corpo_resposta_http(resp):
    try:
        return resp.json()
    except Exception:
        txt = (resp.text or "").strip()
        return txt if txt else "Sem conteúdo"


def normalizar_quebras(msg: str) -> str:
    return str(msg).replace("\r\n", "\n").replace("\r", "\n")


def remover_cabecalho_ajuda(msg: str) -> str:
    msg = normalizar_quebras(msg)
    linhas = msg.split("\n")
    if linhas and linhas[0].strip().upper().startswith("AJUDA:"):
        linhas = linhas[1:]
    return "\n".join(linhas).strip()


def limpar_mensagem_totvs(msg) -> str:
    if msg is None:
        return "Sem conteúdo"
    msg = remover_cabecalho_ajuda(str(msg))
    linhas = [re.sub(r"\s+", " ", linha).strip() for linha in msg.split("\n") if linha.strip()]
    return " ".join(linhas).strip()


def limpar_detalhe_retorno_batch(texto, max_chars=1200) -> str:
    """
    Resume o retorno individual do TOTVS para exibir no processamento em lote.
    Mantém o motivo do erro/retorno, sem esconder a causa quando 4 itens são enviados em sequência.
    """
    if texto is None:
        return "Sem detalhe retornado."

    txt = normalizar_quebras(str(texto)).strip()
    if not txt:
        return "Sem detalhe retornado."

    # Prioriza o que vem após o marcador usado pelas funções de apontamento.
    marcador = "Retorno TOTVS:"
    if marcador in txt:
        txt = txt.split(marcador, 1)[1].strip()
    else:
        linhas = []
        for linha in txt.split("\n"):
            l = linha.strip()
            if not l:
                continue
            upper = l.upper()
            if upper.startswith("FILA APONTADORES:"):
                continue
            if upper.startswith("TOTVS:"):
                continue
            if upper.startswith("PRODUÇÃO:") or upper.startswith("PRODUCAO:"):
                continue
            if upper.startswith("HTTP TOTVS:"):
                continue
            linhas.append(l)
        txt = " ".join(linhas).strip()

    txt = limpar_mensagem_totvs(txt)
    if not txt:
        txt = "Sem detalhe retornado."

    if len(txt) > max_chars:
        txt = txt[:max_chars].rstrip() + "..."

    return txt


def formatar_detalhe_retorno_lote(texto, max_chars=1000) -> str:
    """Mantém as quebras de linha do retorno da API para leitura na tela."""
    if texto is None:
        return "Sem detalhe retornado."

    txt = normalizar_quebras(str(texto)).strip()
    if not txt:
        return "Sem detalhe retornado."

    linhas = []
    for linha in txt.split("\n"):
        linha = re.sub(r"\s+", " ", linha).strip()
        if not linha:
            continue

        upper = linha.upper()
        if upper.startswith("PRODUÇÃO:") or upper.startswith("PRODUCAO:"):
            continue
        if upper.startswith("TOTVS:"):
            continue
        linhas.append(linha)

    detalhe = "\n".join(linhas).strip() or "Sem detalhe retornado."
    if len(detalhe) > max_chars:
        detalhe = detalhe[:max_chars].rstrip() + "..."
    return detalhe


def converter_saldo_para_float(valor):
    if valor is None:
        return None
    txt = str(valor).strip()
    if not txt:
        return None
    txt = txt.replace(".", "").replace(",", ".") if txt.count(",") == 1 and txt.count(".") > 1 else txt.replace(",", ".")
    try:
        return float(txt)
    except Exception:
        return None


def _fmt_qtd_br(valor):
    num = converter_saldo_para_float(valor)
    if num is None:
        return str(valor).strip()
    txt = f"{num:,.2f}"
    txt = txt.replace(",", "X").replace(".", ",").replace("X", ".")
    txt = txt.replace("-", "- ")
    return txt


def _fmt_status_item(valor):
    txt = re.sub(r"\s+", " ", str(valor or "")).strip()
    txt_upper = txt.upper()
    mapa = {
        "SEM SALDO EM ESTOQUE": "Falta de saldo",
        "SALDO INDISPONIVEL": "Saldo indisponível",
        "SALDO INDISPONÍVEL": "Saldo indisponível",
    }
    if txt_upper in mapa:
        return mapa[txt_upper]
    if not txt:
        return "-"
    return txt[:1].upper() + txt[1:]


def extrair_itens_erro_estoque(msg):
    if msg is None:
        return []

    texto = remover_cabecalho_ajuda(str(msg))
    texto = re.sub(r"\s+", " ", texto).strip()

    padrao_item = re.compile(
        r'(?P<produto>[A-Z0-9]{2,}(?:\.[A-Z0-9]{1,})+)'
        r'\s+'
        r'(?P<armazem>[A-Z0-9]{1,10})'
        r'\s+'
        r'(?P<saldo>-?\d+(?:[.,]\d+)?)'
        r'\s+'
        r'(?P<ocorrencia>.*?)(?=(?:[A-Z0-9]{2,}(?:\.[A-Z0-9]{1,})+\s+[A-Z0-9]{1,10}\s+-?\d)|$)',
        flags=re.IGNORECASE,
    )

    itens = []
    for m in padrao_item.finditer(texto):
        produto = m.group("produto").strip()
        armazem = m.group("armazem").strip()
        saldo = m.group("saldo").strip()
        ocorrencia = re.sub(r"\s+", " ", m.group("ocorrencia")).strip()

        if produto.upper() == "PRODUTO":
            continue

        itens.append({
            "produto": produto,
            "armazem": armazem,
            "saldo": saldo,
            "saldo_num": converter_saldo_para_float(saldo),
            "ocorrencia": ocorrencia,
            "motivo": ocorrencia,
        })

    return itens


def formatar_mensagem_tela_totvs(msg):
    if msg is None:
        return "Sem conteúdo", []

    texto = remover_cabecalho_ajuda(str(msg))
    texto_unico = re.sub(r"\s+", " ", texto).strip()
    texto_upper = texto_unico.upper()
    itens = extrair_itens_erro_estoque(texto)

    if (
        "NÃO EXISTE QUANTIDADE SUFICIENTE EM ESTOQUE" in texto_upper
        or "NAO EXISTE QUANTIDADE SUFICIENTE EM ESTOQUE" in texto_upper
    ):
        linhas = [
            "Não existe quantidade suficiente em estoque para atender esta requisição.",
            "",
            "CÓDIGO | ARMAZEM | QUANTIDADE | STATUS",
        ]
        if itens:
            for item in itens:
                codigo = item.get("produto", "").strip()
                armazem = item.get("armazem", "").strip()
                quantidade = _fmt_qtd_br(item.get("saldo"))
                status = _fmt_status_item(item.get("ocorrencia"))
                linhas.append(f"{codigo} | {armazem} | {quantidade} | {status}")
        else:
            linhas.append("Sem itens identificados.")
        return "\n".join(linhas).strip(), itens

    linhas = [
        re.sub(r"\s+", " ", linha).strip()
        for linha in texto.split("\n")
        if linha.strip()
    ]
    return "\n".join(linhas).strip(), itens


RETORNO_TOTVS_LOTE_DUPLICADO = "ERRO NA VERIFICAÇÃO DA API!!"


def retorno_totvs_indica_lote_duplicado(valor) -> bool:
    """
    Regra temporária definida para esta API:
    quando o retorno for exatamente {"note": "ERRO NA VERIFICAÇÃO DA API!!"},
    significa que o lote já foi apontado. Nesse caso o item deve ser concluído
    como APONTADO e não permanecer disponível para novo envio.
    """
    if valor is None:
        return False

    if isinstance(valor, dict):
        # Resposta direta da API.
        for chave in ("note", "message"):
            if chave in valor and retorno_totvs_indica_lote_duplicado(valor.get(chave)):
                return True

        # Registro completo salvo em resposta_api.
        for chave in ("body_json", "body", "mensagem_amigavel", "mensagem_tela"):
            if chave in valor and retorno_totvs_indica_lote_duplicado(valor.get(chave)):
                return True
        return False

    if isinstance(valor, (list, tuple)):
        return any(retorno_totvs_indica_lote_duplicado(item) for item in valor)

    texto = str(valor).strip()
    if not texto:
        return False

    # Se vier como JSON serializado, abre e verifica o campo note.
    if texto[:1] in ("{", "["):
        try:
            convertido = json.loads(texto)
            if convertido != valor and retorno_totvs_indica_lote_duplicado(convertido):
                return True
        except Exception:
            pass

    normalizado = re.sub(r"\s+", " ", remover_cabecalho_ajuda(texto)).strip().upper()

    # Aceita somente a mensagem operacional definida para lote duplicado,
    # mas tolera variações de quantidade de exclamações e espaços no fim.
    # A regra é global porque esta função é usada pelo mesmo interpretador
    # de retorno TOTVS em MOLA, MANGA, PNM e EIXO.
    normalizado_base = normalizado.rstrip("! .").strip()
    return normalizado_base in {
        "ERRO NA VERIFICAÇÃO DA API",
        "ERRO NA VERIFICACAO DA API",
    }


def texto_indica_erro_api_totvs(texto) -> bool:
    """
    Algumas rotinas REST do Protheus retornam HTTP 200 mesmo quando a regra
    interna da API falha. Nesses casos o corpo vem com texto de erro e não
    pode ser tratado como TOTVS OK.

    Exceção operacional: o retorno exato de verificação da API representa
    lote já apontado e, portanto, é tratado como conclusão válida.
    """
    if retorno_totvs_indica_lote_duplicado(texto):
        return False

    txt = limpar_mensagem_totvs(texto)
    upper = txt.upper()
    if not upper:
        return False

    gatilhos = [
        "ERRO NA VERIFICAÇÃO DA API",
        "ERRO NA VERIFICACAO DA API",
        "ERRO NA API",
        "FALHA NA API",
        "FALHA AO",
        "OP NÃO EXISTE",
        "OP NAO EXISTE",
        "NÃO EXISTE QUANTIDADE SUFICIENTE EM ESTOQUE",
        "NAO EXISTE QUANTIDADE SUFICIENTE EM ESTOQUE",
        "SALDO INDISPON",
        "USUÁRIO OU SENHA",
        "USUARIO OU SENHA",
        "NÃO AUTORIZADO",
        "NAO AUTORIZADO",
        "UNAUTHORIZED",
        "FORBIDDEN",
    ]
    if any(g in upper for g in gatilhos):
        return True

    # Caso o retorno seja simplesmente "ERRO ..." sem um campo errorId.
    return upper.startswith("ERRO") or upper.startswith("ERROR")


def log_apontamento_sucesso_valido(log) -> bool:
    """Valida logs antigos também: se gravou sucesso=true mas o retorno contém ERRO, não conta como apontado."""
    if not bool((log or {}).get("sucesso")):
        return False
    retorno = (log or {}).get("retorno") or ""
    return not texto_indica_erro_api_totvs(retorno)


def fila_totvs_enviada_valida(fila) -> bool:
    """
    Considera concluído quando a fila está ENVIADA e não há erro real.
    O retorno específico de lote duplicado também é válido, pois representa
    um lote que já está apontado no TOTVS.
    """
    fila = fila or {}
    if normalizar_status_fila(fila.get("status")) != "enviado":
        return False

    resposta = fila.get("resposta_api") or ""
    if retorno_totvs_indica_lote_duplicado(resposta):
        return True

    ultimo_erro = normalizar_texto(fila.get("ultimo_erro"))
    if ultimo_erro:
        return False

    return not texto_indica_erro_api_totvs(resposta)


def marcar_fila_enviada_invalida_como_erro(fila, numero_serie=None, op=None, tipo_producao=None, linha=None):
    """Reabre como ERRO uma fila antiga marcada como enviada com retorno inválido."""
    fila = dict(fila or {})
    fila_id = fila.get("id")
    if not fila_id:
        return fila

    resposta = fila.get("resposta_api") or ""
    motivo = limpar_mensagem_totvs(resposta) or "Retorno TOTVS inválido."
    if len(motivo) > 1200:
        motivo = motivo[:1200].rstrip() + "..."

    try:
        atualizar_item_fila(
            fila_id,
            {
                "status": "erro",
                "ultimo_erro": motivo,
            },
        )
        fila["status"] = "erro"
        fila["ultimo_erro"] = motivo
    except Exception:
        pass

    apontamento_id = fila.get("apontamento_id")
    if apontamento_id:
        atualizar_status_apontamento(
            apontamento_id,
            "erro",
            linha=linha,
            tipo_producao=tipo_producao,
            numero_serie=numero_serie,
            op=op,
        )
    return fila



def interpretar_retorno_totvs(response):
    corpo = corpo_resposta_http(response)

    if isinstance(corpo, dict):
        body_raw = json.dumps(corpo, ensure_ascii=False, indent=2)

        note = corpo.get("note")
        message = corpo.get("message")
        error = corpo.get("error")
        error_id = corpo.get("errorId")

        mensagem_base = note or message or error or body_raw

        lote_ja_apontado = retorno_totvs_indica_lote_duplicado(corpo)

        if lote_ja_apontado:
            mensagem_amigavel = "Lote já apontado anteriormente no TOTVS."
            mensagem_tela = "LOTE JÁ APONTADO - considerado como APONTADO e retirado da fila."
            itens_estoque = []
        else:
            mensagem_amigavel = limpar_mensagem_totvs(mensagem_base)
            mensagem_tela, itens_estoque = formatar_mensagem_tela_totvs(mensagem_base)

        texto_upper = mensagem_amigavel.upper()
        erro_negocio = bool(error_id or error) and not lote_ja_apontado
        if "OP NÃO EXISTE" in texto_upper or "OP NAO EXISTE" in texto_upper:
            erro_negocio = True
        if not lote_ja_apontado and (
            texto_indica_erro_api_totvs(mensagem_base)
            or texto_indica_erro_api_totvs(body_raw)
        ):
            erro_negocio = True

        sucesso = (200 <= response.status_code < 300) and (lote_ja_apontado or not erro_negocio)

        return {
            "sucesso": sucesso,
            "lote_ja_apontado": lote_ja_apontado,
            "status_code": response.status_code,
            "body_raw": body_raw,
            "body_json": corpo,
            "mensagem_amigavel": mensagem_amigavel,
            "mensagem_tela": mensagem_tela,
            "itens_estoque": itens_estoque,
            "headers": dict(response.headers),
        }

    body_raw = str(corpo)
    lote_ja_apontado = retorno_totvs_indica_lote_duplicado(body_raw)
    if lote_ja_apontado:
        mensagem_amigavel = "Lote já apontado anteriormente no TOTVS."
        mensagem_tela = "LOTE JÁ APONTADO - considerado como APONTADO e retirado da fila."
        itens_estoque = []
    else:
        mensagem_amigavel = limpar_mensagem_totvs(body_raw)
        mensagem_tela, itens_estoque = formatar_mensagem_tela_totvs(body_raw)

    texto_upper = mensagem_amigavel.upper()

    erro_negocio = "OP NÃO EXISTE" in texto_upper or "OP NAO EXISTE" in texto_upper
    if not lote_ja_apontado and texto_indica_erro_api_totvs(body_raw):
        erro_negocio = True
    sucesso = (200 <= response.status_code < 300) and (lote_ja_apontado or not erro_negocio)

    return {
        "sucesso": sucesso,
        "lote_ja_apontado": lote_ja_apontado,
        "status_code": response.status_code,
        "body_raw": body_raw,
        "body_json": None,
        "mensagem_amigavel": mensagem_amigavel,
        "mensagem_tela": mensagem_tela,
        "itens_estoque": itens_estoque,
        "headers": dict(response.headers),
    }


def apontar_op_totvs(op: str, lotectl: str, username: str, password: str):
    if not username or not password:
        return False, {"erro": "Informe usuário e senha do TOTVS."}

    # Última barreira antes do POST: mantém a OP como string de 11 dígitos.
    # Assim, OPs iniciadas por zero chegam ao TOTVS sem perder o primeiro dígito.
    op_texto = normalizar_op_totvs(op)
    if not op_texto or not op_texto.isdigit() or len(op_texto) != 11:
        return False, {
            "erro": f"OP inválida para envio ao TOTVS: '{op_texto}'. A OP deve possuir 11 dígitos.",
            "op_recebida": op_texto,
        }

    payload = {
        "quant": 1,
        "lotectl": lotectl if lotectl else " ",
        "op": op_texto,
    }

    url = f"{TOTVS_API_BASE}/NEW"

    try:
        response = requests.post(
            url,
            json=payload,
            headers=headers_totvs(),
            auth=HTTPBasicAuth(username, password),
            timeout=TOTVS_TIMEOUT
        )

        interpretado = interpretar_retorno_totvs(response)

        retorno = {
            "url": url,
            "payload": payload,
            "status_code": interpretado["status_code"],
            "headers": interpretado["headers"],
            "body": interpretado["body_raw"],
            "body_json": interpretado["body_json"],
            "mensagem_amigavel": interpretado["mensagem_amigavel"],
            "mensagem_tela": interpretado["mensagem_tela"],
            "itens_estoque": interpretado["itens_estoque"],
            "lote_ja_apontado": bool(interpretado.get("lote_ja_apontado")),
        }

        return interpretado["sucesso"], retorno

    except Exception as e:
        return False, {
            "url": url,
            "payload": payload,
            "erro": f"Falha ao chamar API TOTVS: {e}"
        }




# =========================
# FILA TOTVS - MESMA LÓGICA DO APP DE APONTAMENTO
# =========================
def agora_iso():
    return _agora_utc_iso()


def normalizar_status_bd(valor):
    txt = _normaliza_codigo(valor).lower()
    if txt in ("apontado", "ok", "enviado"):
        return "apontado"
    if txt in ("erro", "error"):
        return "erro"
    return "pendente"


def normalizar_status_fila(valor):
    txt = _normaliza_codigo(valor).lower()
    if txt in ("enviado", "apontado", "ok"):
        return "enviado"
    if txt in ("erro", "error"):
        return "erro"
    if txt in ("removido", "removida"):
        return "removido"
    return "pendente"


def resolver_linha(linha=None, tipo_producao=None):
    linha_norm = _normaliza_codigo(linha).upper()
    tipo_norm = _normaliza_codigo(tipo_producao).upper()

    if linha_norm in ("MANGA_PNM", "MOLA", "EIXO", "ESTEIRA", "APONTADORES"):
        return linha_norm
    if tipo_norm == "MOLA":
        return "MOLA"
    if tipo_norm in ("EIXO", "EIXOS"):
        return "EIXO"
    if tipo_norm == "ESTEIRA":
        return "ESTEIRA"
    return "MANGA_PNM"


def get_apontamentos_table(linha=None, tipo_producao=None):
    linha_resolvida = resolver_linha(linha, tipo_producao)
    if linha_resolvida == "APONTADORES":
        return None
    if linha_resolvida == "MOLA":
        return "apontamentos_mola"
    if linha_resolvida in ("EIXO", "ESTEIRA"):
        return "apontamentos"
    return "apontamentos_manga_pnm"


def atualizar_status_apontamento(apontamento_id, novo_status, linha=None, tipo_producao=None, numero_serie=None, op=None):
    """
    Atualiza o status da produção quando a tabela possui essa coluna.

    A tabela public.apontamentos usada pelo EIXO não possui a coluna status
    neste ambiente. Para ela, a fonte oficial do andamento é
    fila_apontamento_totvs.status, então não fazemos SELECT/PATCH em status.
    """
    table_name = get_apontamentos_table(linha, tipo_producao)
    if not table_name:
        return False

    # Evita os HTTP 400 vistos no EIXO: coluna status não existe em apontamentos.
    if table_name == "apontamentos":
        return True

    status_norm = normalizar_status_bd(novo_status)
    ids_candidatos = []

    def add_id(valor):
        try:
            valor = int(valor)
        except Exception:
            return
        if valor not in ids_candidatos:
            ids_candidatos.append(valor)

    add_id(apontamento_id)

    try:
        params = {
            "select": "id",
            "order": "id.desc",
            "limit": "20",
        }
        if numero_serie:
            params["numero_serie"] = f"eq.{_normaliza_codigo(numero_serie)}"
        if op:
            params["op"] = f"eq.{normalizar_op_totvs(op)}"
        if table_name != "apontamentos_mola" and tipo_producao:
            params["tipo_producao"] = f"eq.{_normaliza_codigo(tipo_producao)}"

        for row in supabase_get(table_name, params) or []:
            add_id(row.get("id"))
    except Exception:
        pass

    if not ids_candidatos:
        return False

    for cid in ids_candidatos:
        try:
            supabase_patch(
                table_name,
                {"id": f"eq.{cid}"},
                {"status": status_norm},
            )
            return True
        except Exception:
            continue

    return False


def chave_apontamento_fila_totvs(apontamento_id):
    """
    Converte o ID da produção para uma chave compatível com o BIGINT da
    fila_apontamento_totvs.

    - MOLA/MANGA/PNM: mantém o ID numérico original.
    - EIXO: o ID é UUID; gera um BIGINT negativo, estável e determinístico.

    O uso de valores negativos reserva um espaço separado dos IDs numéricos
    normais, que são positivos, e evita erro 22P02 no PostgREST.
    """
    valor = _normaliza_codigo(apontamento_id)
    if not valor:
        return None

    if re.fullmatch(r"-?\d+", valor):
        try:
            return int(valor)
        except Exception:
            return None

    digest = hashlib.sha256(valor.lower().encode("utf-8")).digest()
    numero = int.from_bytes(digest[:8], byteorder="big", signed=False)
    numero = numero & 0x7FFFFFFFFFFFFFFF
    if numero == 0:
        numero = 1
    return -numero


def buscar_item_fila_por_apontamento(
    apontamento_id,
    numero_serie=None,
    op=None,
    tipo_producao=None,
):
    """
    Busca a fila usando uma chave BIGINT segura.

    Para o EIXO, o UUID nunca é enviado ao filtro apontamento_id, porque essa
    coluna é BIGINT no Supabase. Como compatibilidade, também procura por
    série + OP + tipo, permitindo reutilizar registros antigos.
    """
    chave_fila = chave_apontamento_fila_totvs(apontamento_id)

    if chave_fila is not None:
        try:
            dados = supabase_get(
                "fila_apontamento_totvs",
                {
                    "select": "*",
                    "apontamento_id": f"eq.{chave_fila}",
                    "order": "id.desc",
                    "limit": "1",
                },
            )
            if dados:
                return dados[0]
        except Exception:
            pass

    numero_serie = _normaliza_codigo(numero_serie)
    op = normalizar_op_totvs(op)
    tipo_producao = _normaliza_codigo(tipo_producao).upper()

    if numero_serie and op:
        params = {
            "select": "*",
            "numero_serie": f"eq.{numero_serie}",
            "op": f"eq.{op}",
            "order": "id.desc",
            "limit": "1",
        }
        if tipo_producao:
            params["tipo_producao"] = f"eq.{tipo_producao}"
        try:
            dados = supabase_get("fila_apontamento_totvs", params)
            return dados[0] if dados else None
        except Exception:
            return None

    return None


def _erro_duplicidade_fila_totvs(erro) -> bool:
    """Identifica conflito da chave única apontamento_id na fila TOTVS."""
    txt = str(erro or "").upper()
    return (
        "HTTP 409" in txt
        or "23505" in txt
        or "DUPLICATE KEY" in txt
        or "ALREADY EXISTS" in txt
    )


def criar_item_fila_totvs(apontamento_id, numero_serie, op, tipo_producao, usuario):
    chave_fila = chave_apontamento_fila_totvs(apontamento_id)
    if chave_fila is None:
        raise RuntimeError("apontamento_id vazio ao criar fila TOTVS.")

    numero_serie = _normaliza_codigo(numero_serie)
    op = normalizar_op_totvs(op)
    tipo_producao = _normaliza_codigo(tipo_producao).upper()

    payload = {
        "apontamento_id": chave_fila,
        "numero_serie": numero_serie,
        "op": op,
        "tipo_producao": tipo_producao,
        "usuario": _normaliza_codigo(usuario),
        "data_hora": agora_iso(),
        "status": "pendente",
        "tentativas": 0,
        "ultimo_erro": None,
        "resposta_api": None,
    }

    try:
        dados = supabase_post("fila_apontamento_totvs", payload)
        return dados[0] if dados else None
    except Exception as e:
        if not _erro_duplicidade_fila_totvs(e):
            raise

        for tentativa in range(3):
            fila_existente = buscar_item_fila_por_apontamento(
                apontamento_id,
                numero_serie=numero_serie,
                op=op,
                tipo_producao=tipo_producao,
            )
            if fila_existente:
                return fila_existente

            if tentativa < 2:
                time.sleep(0.20)

        raise RuntimeError(
            "A fila TOTVS já existe para este apontamento, "
            "mas não foi possível recuperar o registro existente."
        ) from e


def atualizar_item_fila(fila_id, payload):
    supabase_patch(
        "fila_apontamento_totvs",
        {"id": f"eq.{int(fila_id)}"},
        payload,
    )


def reativar_item_fila_totvs(fila, numero_serie, op, tipo_producao, usuario):
    """Reabre o mesmo registro quando a fila foi marcada como removida."""
    fila = dict(fila or {})
    fila_id = fila.get("id")
    if not fila_id:
        return fila

    payload = {
        "numero_serie": _normaliza_codigo(numero_serie),
        "op": normalizar_op_totvs(op),
        "tipo_producao": _normaliza_codigo(tipo_producao),
        "usuario": _normaliza_codigo(usuario),
        "data_hora": agora_iso(),
        "status": "pendente",
        "tentativas": 0,
        "ultimo_erro": None,
        "resposta_api": None,
    }
    atualizar_item_fila(fila_id, payload)
    fila.update(payload)
    return fila


def salvar_ocorrencias_apontamento_totvs(numero_serie, op, tipo_producao, usuario, itens_estoque, resposta_api, tentativas):
    numero_serie = _normaliza_codigo(numero_serie)
    op = normalizar_op_totvs(op)
    tipo_producao = _normaliza_codigo(tipo_producao)
    usuario = _normaliza_codigo(usuario)

    if not itens_estoque:
        return

    for item in itens_estoque:
        codigo = _normaliza_codigo(item.get("produto"))
        ocorrencia = normalizar_texto(item.get("ocorrencia") or item.get("motivo"))

        if not codigo or not ocorrencia:
            continue

        try:
            existente = supabase_get(
                "ocorrencias_apontamento_totvs",
                {
                    "select": "id",
                    "numero_serie": f"eq.{numero_serie}",
                    "op": f"eq.{op}",
                    "codigo": f"eq.{codigo}",
                    "ocorrencia": f"eq.{ocorrencia}",
                    "limit": "1",
                },
            )
            if existente:
                continue
        except Exception:
            pass

        payload = {
            "numero_serie": numero_serie,
            "op": op,
            "codigo": codigo,
            "quantidade": item.get("saldo_num"),
            "tipo_producao": tipo_producao,
            "usuario": usuario,
            "data_hora": agora_iso(),
            "armazem": item.get("armazem"),
            "ocorrencia": ocorrencia,
            "tentativas": int(tentativas),
            "resposta_api": resposta_api,
        }

        try:
            supabase_post("ocorrencias_apontamento_totvs", payload)
        except Exception:
            pass


def garantir_fila_totvs_para_checklist(item_apontamento, usuario):
    """
    Liga o checklist à mesma fila_apontamento_totvs usada pelo app normal.
    - Reutiliza fila pendente/erro.
    - Não cria duplicidade.
    - Se já estiver ENVIADO, apenas confirma o status da produção.
    """
    apontamento_id = _normaliza_codigo(
        item_apontamento.get("id") or item_apontamento.get("apontamento_id")
    )
    numero_serie = _normaliza_codigo(item_apontamento.get("numero_serie"))
    op = normalizar_op_totvs(item_apontamento.get("op"))
    tipo_producao = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper()
    linha = linha_atual_app()

    if not apontamento_id:
        table_name = get_apontamentos_table(linha, tipo_producao)
        if table_name:
            campos = "id,numero_serie,op"
            if table_name != "apontamentos_mola":
                campos += ",tipo_producao"
            params = {
                "select": campos,
                "numero_serie": f"eq.{numero_serie}",
                "op": f"eq.{op}",
                "order": "id.desc",
                "limit": "1",
            }
            if table_name != "apontamentos_mola" and tipo_producao:
                params["tipo_producao"] = f"eq.{tipo_producao}"
            dados = supabase_get(table_name, params)
            if dados:
                apontamento_id = _normaliza_codigo(dados[0].get("id"))

    if not apontamento_id:
        raise RuntimeError("Não encontrei apontamento_id da produção para criar fila TOTVS.")

    fila = buscar_item_fila_por_apontamento(
        apontamento_id,
        numero_serie=numero_serie,
        op=op,
        tipo_producao=tipo_producao,
    )
    if fila:
        status = normalizar_status_fila(fila.get("status"))
        if status == "enviado":
            if fila_totvs_enviada_valida(fila):
                atualizar_status_apontamento(
                    apontamento_id,
                    "apontado",
                    linha=linha,
                    tipo_producao=tipo_producao,
                    numero_serie=numero_serie,
                    op=op,
                )
                return fila
            fila = marcar_fila_enviada_invalida_como_erro(
                fila,
                numero_serie=numero_serie,
                op=op,
                tipo_producao=tipo_producao,
                linha=linha,
            )
            status = normalizar_status_fila(fila.get("status"))
        if status in ("pendente", "erro"):
            return fila
        if status == "removido":
            return reativar_item_fila_totvs(
                fila,
                numero_serie=numero_serie,
                op=op,
                tipo_producao=tipo_producao,
                usuario=usuario,
            )

    atualizar_status_apontamento(
        apontamento_id,
        "pendente",
        linha=linha,
        tipo_producao=tipo_producao,
        numero_serie=numero_serie,
        op=op,
    )
    fila = criar_item_fila_totvs(
        apontamento_id,
        numero_serie,
        op,
        tipo_producao,
        usuario,
    )
    if not fila:
        raise RuntimeError("Não foi possível criar item na fila_apontamento_totvs.")

    # Proteção adicional para conflito 409: se o POST recuperou uma fila
    # anteriormente removida, reabre o próprio registro em vez de criar outro.
    if normalizar_status_fila(fila.get("status")) == "removido":
        fila = reativar_item_fila_totvs(
            fila,
            numero_serie=numero_serie,
            op=op,
            tipo_producao=tipo_producao,
            usuario=usuario,
        )
    return fila



def executar_apontamento_fila_totvs(fila_item, username, password, linha_atual=None):
    fila_id = int(fila_item["id"])
    # Na linha EIXO o apontamento_id é UUID. Preserve como texto.
    apontamento_id = _normaliza_codigo(fila_item.get("apontamento_id"))
    numero_serie = _normaliza_codigo(fila_item.get("numero_serie"))
    op = normalizar_op_totvs(fila_item.get("op"))
    tipo_producao = _normaliza_codigo(fila_item.get("tipo_producao"))
    usuario = _normaliza_codigo(fila_item.get("usuario")) or _normaliza_codigo(username)
    tentativas = int(fila_item.get("tentativas") or 0) + 1
    linha_resolvida = resolver_linha(linha_atual, tipo_producao)

    sucesso, retorno = apontar_op_totvs(op, numero_serie, username, password)

    if retorno.get("erro"):
        atualizar_item_fila(
            fila_id,
            {
                "status": "erro",
                "tentativas": tentativas,
                "ultimo_erro": retorno["erro"],
                "resposta_api": retorno["erro"],
            },
        )
        atualizar_status_apontamento(apontamento_id, "erro", linha=linha_resolvida, tipo_producao=tipo_producao, numero_serie=numero_serie, op=op)
        return {
            "producao_status": "OK",
            "totvs_status": "ERRO",
            "texto": f"PRODUÇÃO: OK\nTOTVS: ERRO\n\n{retorno['erro']}",
            "numero_serie": numero_serie,
            "op": op,
            "tipo": tipo_producao,
        }

    resposta_json = json.dumps(
        {
            "url": retorno.get("url"),
            "payload": retorno.get("payload"),
            "status_code": retorno.get("status_code"),
            "headers": retorno.get("headers"),
            "body": retorno.get("body"),
            "body_json": retorno.get("body_json"),
            "mensagem_amigavel": retorno.get("mensagem_amigavel"),
            "mensagem_tela": retorno.get("mensagem_tela"),
            "itens_estoque": retorno.get("itens_estoque", []),
            "lote_ja_apontado": bool(retorno.get("lote_ja_apontado")),
        },
        ensure_ascii=False,
        indent=2,
    )

    if sucesso:
        atualizar_item_fila(
            fila_id,
            {
                "status": "enviado",
                "tentativas": tentativas,
                "ultimo_erro": None,
                "resposta_api": resposta_json,
            },
        )
        atualizar_status_apontamento(apontamento_id, "apontado", linha=linha_resolvida, tipo_producao=tipo_producao, numero_serie=numero_serie, op=op)
        status_totvs_tela = (
            "TOTVS: OK - LOTE JÁ APONTADO\n"
            if retorno.get("lote_ja_apontado")
            else "TOTVS: OK\n"
        )
        return {
            "producao_status": "OK",
            "totvs_status": "OK",
            "texto": (
                "PRODUÇÃO: OK\n"
                f"{status_totvs_tela}"
                f"HTTP TOTVS: {retorno.get('status_code')}\n\n"
                f"Retorno TOTVS:\n{retorno.get('mensagem_tela') or retorno.get('mensagem_amigavel') or 'OK'}"
            ),
            "numero_serie": numero_serie,
            "op": op,
            "tipo": tipo_producao,
        }

    atualizar_item_fila(
        fila_id,
        {
            "status": "erro",
            "tentativas": tentativas,
            "ultimo_erro": retorno.get("mensagem_amigavel") or "Erro no TOTVS",
            "resposta_api": resposta_json,
        },
    )
    atualizar_status_apontamento(apontamento_id, "erro", linha=linha_resolvida, tipo_producao=tipo_producao, numero_serie=numero_serie, op=op)

    itens = retorno.get("itens_estoque", [])
    if itens:
        salvar_ocorrencias_apontamento_totvs(
            numero_serie=numero_serie,
            op=op,
            tipo_producao=tipo_producao,
            usuario=usuario,
            itens_estoque=itens,
            resposta_api=resposta_json,
            tentativas=tentativas,
        )

    return {
        "producao_status": "OK",
        "totvs_status": "ERRO",
        "texto": (
            "PRODUÇÃO: OK\n"
            "TOTVS: ERRO\n"
            f"HTTP TOTVS: {retorno.get('status_code')}\n\n"
            f"Retorno TOTVS:\n{retorno.get('mensagem_tela') or retorno.get('mensagem_amigavel') or 'Erro'}"
        ),
        "numero_serie": numero_serie,
        "op": op,
        "tipo": tipo_producao,
    }


def mensagem_http_totvs(status_code, retorno=None):
    """Traduz erros HTTP mais comuns da API TOTVS para mensagem clara na tela."""
    try:
        status_code = int(status_code or 0)
    except Exception:
        status_code = 0

    if status_code == 401:
        return "HTTP TOTVS: 401 - Não autorizado. Verifique usuário/senha TOTVS ou permissão do usuário no Protheus."
    if status_code == 403:
        return "HTTP TOTVS: 403 - Acesso negado. Usuário autenticou, mas não tem permissão para esta rotina."
    if status_code == 404:
        return "HTTP TOTVS: 404 - Endpoint não encontrado. Confira TOTVS_API_BASE no teste.env."
    if status_code >= 500:
        return f"HTTP TOTVS: {status_code} - Erro interno no serviço TOTVS. Tente novamente e, se persistir, acione TI/TOTVS."
    if status_code:
        return f"HTTP TOTVS: {status_code}"
    return "HTTP TOTVS: sem resposta HTTP"


def resumo_retorno_totvs(retorno):
    if not isinstance(retorno, dict):
        return str(retorno or "Sem retorno")
    status_code = retorno.get("status_code")
    base = mensagem_http_totvs(status_code, retorno)
    detalhe = (
        retorno.get("mensagem_tela")
        or retorno.get("mensagem_amigavel")
        or retorno.get("erro")
        or retorno.get("body")
        or "Sem detalhe retornado."
    )
    detalhe = limpar_mensagem_totvs(detalhe)
    if detalhe and detalhe != "Sem conteúdo":
        return f"{base}\n\nRetorno TOTVS:\n{detalhe}"
    return base


def executar_apontamento_totvs_checklist(item_apontamento, usuario, origem="CHECKLIST_CONFORME"):
    """
    Usa exclusivamente a rotina do app normal:
    fila_apontamento_totvs -> executar_apontamento_fila_totvs -> atualização da fila e produção.
    Não grava em checklist_apontamento_totvs_log.
    """
    numero_serie = _normaliza_codigo(item_apontamento.get("numero_serie"))
    op = normalizar_op_totvs(item_apontamento.get("op"))

    if not numero_serie or not op:
        return False, "OP ou número de série vazio. Apontamento TOTVS bloqueado."
    if not TOTVS_API_BASE:
        return False, "TOTVS_API_BASE não configurada."

    user = ""
    password = ""
    try:
        app = App.get_running_app()
        user = normalizar_texto(getattr(app, "totvs_user", ""))
        password = normalizar_texto(getattr(app, "totvs_pass", ""))
    except Exception:
        pass

    user = user or TOTVS_USERNAME
    password = password or TOTVS_PASSWORD

    if not user or not password:
        return False, "Login TOTVS não informado. Faça login novamente com usuário e senha do TOTVS."

    try:
        fila = garantir_fila_totvs_para_checklist(item_apontamento, usuario or user)

        if fila_totvs_enviada_valida(fila):
            detalhe = (
                "PRODUÇÃO: OK\n"
                "TOTVS: OK\n\n"
                "Apontamento já estava concluído na fila_apontamento_totvs."
            )
            return True, detalhe

        resultado = executar_apontamento_fila_totvs(
            fila,
            user,
            password,
            linha_atual=linha_atual_app(),
        )
        sucesso = _normaliza_codigo(resultado.get("totvs_status")).upper() == "OK"
        detalhe = resultado.get("texto") or ""

        # Não grava log paralelo. O status e o retorno ficam exclusivamente
        # na fila_apontamento_totvs, igual ao app normal de apontamento.
        return sucesso, detalhe
    except Exception as e:
        return False, (
            "PRODUÇÃO: OK\n"
            "TOTVS: ERRO\n\n"
            f"Falha ao executar a rotina normal de apontamento: {e}"
        )



def produto_conforme_por_respostas(respostas, total_itens):
    for idx in range(1, int(total_itens) + 1):
        if status_emoji_para_texto(respostas.get(idx)) == "Não Conforme":
            return False
    return True


def itens_nao_conformes_checklist(item_apontamento, respostas, complementos):
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper()
    perguntas = perguntas_por_tipo(tipo)
    keys = item_keys_por_tipo(tipo)
    itens = []
    for idx, pergunta in enumerate(perguntas, start=1):
        if status_emoji_para_texto(respostas.get(idx)) != "Não Conforme":
            continue
        item_key = keys.get(idx, f"ITEM_{idx}")
        itens.append({
            "idx": idx,
            "item": item_key,
            "pergunta": pergunta,
            "observacao": normalizar_texto(complementos.get(idx, "")),
        })
    return itens


def criar_fila_retrabalho_checklist(item_apontamento, respostas, complementos, usuario):
    """Cria um registro por item Não Conforme. Duplicidades abertas são ignoradas."""
    numero_serie = _normaliza_codigo(item_apontamento.get("numero_serie"))
    op = normalizar_op_totvs(item_apontamento.get("op"))
    tipo = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper()
    linha = linha_atual_app()
    apontamento_id = item_apontamento.get("id")
    criados = 0

    for item_nc in itens_nao_conformes_checklist(item_apontamento, respostas, complementos):
        item_key = item_nc["item"]
        try:
            existente = supabase_get(
                TABELA_RETRABALHO_CHECKLIST,
                {
                    "select": "id,status_retrabalho",
                    "numero_serie": f"eq.{numero_serie}",
                    "op": f"eq.{op}",
                    "item": f"eq.{item_key}",
                    "status_retrabalho": "in.(PENDENTE,REPROVADO_NOVAMENTE)",
                    "limit": "1",
                },
            )
        except Exception:
            existente = []

        if existente:
            continue

        payload = {
            "numero_serie": numero_serie,
            "op": op,
            "tipo_producao": tipo,
            "linha": linha,
            "apontamento_id": int(apontamento_id) if str(apontamento_id or "").isdigit() else None,
            "item": item_key,
            "pergunta": item_nc["pergunta"],
            "status_item": "NAO_CONFORME",
            "observacao_origem": item_nc["observacao"],
            "usuario_origem": _normaliza_codigo(usuario),
            "criado_em": _agora_utc_iso(),
            "status_retrabalho": "PENDENTE",
            "observacao_correcao": None,
            "corrigido_em": None,
            "usuario_correcao": None,
        }
        supabase_post(TABELA_RETRABALHO_CHECKLIST, payload)
        criados += 1
    return criados


def processar_fluxo_pos_checklist(item_apontamento, respostas, complementos, usuario):
    """
    Salva o checklist e aplica o gate da qualidade.
    A partir desta versão, checklist CONFORME não chama a API automaticamente.
    Ele fecha como OK-REVISADO e libera o botão APONTAR na lista.
    """
    salvar_checklist_supabase(item_apontamento, respostas, complementos, usuario)
    total = len(perguntas_por_tipo(item_apontamento.get("tipo_producao")))

    if produto_conforme_por_respostas(respostas, total):
        return "Checklist CONFORME salvo. Produto fechado como OK-REVISADO e liberado para APONTAR."

    qtd_retrabalho = criar_fila_retrabalho_checklist(item_apontamento, respostas, complementos, usuario)
    return (
        "Checklist NÃO CONFORME salvo. Apontamento TOTVS bloqueado.\n"
        f"Produto enviado para RETRABALHO com {qtd_retrabalho} item(ns) pendente(s)."
    )


PERGUNTAS_MANGA_PNM_BASE = [
    "Etiqueta do produto – As informações estão corretas / legíveis conforme modelo e gravação do eixo?",
    "Placa do Inmetro está correta / fixada e legível? Número corresponde à viga? Gravação do número de série da viga está legível e pintada?",
    "Etiqueta do ABS está conforme? Com número de série compatível ao da viga? Teste do ABS está aprovado?",
    "Rodagem – tipo correto? Especifique o modelo",
    "Graxeiras e Anéis elásticos estão em perfeito estado?",
    "Sistema de atuação correto? Springs ou cuícas em perfeitas condições? Especifique o modelo:",
    "Catraca do freio correta? Especifique modelo",
    "Tampa do cubo correta, livre de avarias e pintura nos critérios? As tampas dos cubos dos ambos os lados são iguais?",
    "Pintura do eixo livre de oxidação, isento de escorrimento, pontos sem tinta e camada conforme padrão?",
    "Os cordões de solda do eixo estão conformes?",
    "As caixas estão corretas? Escreva qual o modelo:",
    "As porcas da bolsa dos suspensores estão devidamente assentadas e apertadas?",
    "Etiqueta Téc. pede suspensor?",
    "Etiqueta Téc. pede Suporte da Bolsa?",
    "Etiqueta Téc. pede Mão Francesa?",
]
ITEM_KEYS_MANGA_PNM = {
    1: "ETIQUETA", 2: "PLACA_IMETRO_E_NUMERO_SERIE", 3: "TESTE_ABS", 4: "RODAGEM",
    5: "GRAXEIRAS", 6: "SISTEMA_ATUACAO", 7: "CATRACA_FREIO", 8: "TAMPA_CUBO",
    9: "PINTURA_EIXO", 10: "SOLDA", 11: "CAIXAS", 12: "PORCAS",
    13: "FALTA_SUSPENSOR", 14: "FALTA_SPT_BOLSA", 15: "FALTA_MAO_FRANCESA",
    16: "ENTRE_CENTRO_BRACOS", 17: "GRAU_DIVERGENTE", 18: "MEDIDA_BSAP",
    19: "PRESILHA_ABS", 20: "PLACA_CAIXA",
}
ITEM_MANGA_ENTRE_CENTRO_BRACOS_IDX = 16
ITEM_MANGA_BSAP_IDX = 18
OPCOES_MODELOS_MANGA_PNM = {
    4: ["", "Single", "Aço", "Alumínio", "N/A"],
    6: ["", "Spring", "Cuíca", "N/A"],
    7: ["", "Automático", "Manual", "N/A"],
    10: ["", "Conforme", "Respingo", "Falta de cordão", "Porosidade", "Falta de Fusão"],
}
ITENS_TEXTO_MANGA_PNM = {11, 17}
ITENS_SIM_NAO_MANGA_PNM = {12, 13, 14, 15}

PERGUNTAS_MOLA = [
    "Etiqueta do produto – As informações estão corretas / legíveis conforme modelo e gravação do eixo?",
    "Placa do Inmetro está correta / fixada e legível? Número corresponde à viga?",
    "A cor (Letra) do número de série é compatível com a etiqueta? Informe cor:",
    "Os grampos estão conforme a estrutura? Informe dimensão:",
    "Qual o feixe de mola utilizado?",
    "A medida do entre centro dos feixes está correta?",
    "Qual o comprimento do braço fixo utilizado?",
    "Qual o comprimento do braço móvel utilizado?",
    "Os parafusos dos braços estão apertados?",
    "Porcas das bases laterais do Rack estão corretamente apertadas?",
    "Tampa do cubo, pintura e graxeiras estão conforme? As graxeiras estão em perfeito estado? Sem Avaria?",
    "Qual sistema de freio a etiqueta pede?",
]
ITEM_KEYS_MOLA = {
    1: "ETIQUETA", 2: "PLACA_INMETRO", 3: "COR_DA_VIGA", 4: "GRAMPO", 5: "FEIXE_DE_MOLA",
    6: "ENTRE_CENTRO", 7: "BRACO_FIXO", 8: "BRACO_MOVEL", 9: "PARAFUSO_DOS_BRACOS",
    10: "RAQUEAMENTO", 11: "COMPONENTES", 12: "SISTEMA_FREIO",
}
ITENS_OBS_OBRIGATORIA_MOLA = {3, 4, 5, 6, 7, 8}
OPCOES_SISTEMA_FREIO_MOLA = {12: ["", "Spring", "Cuíca", "Spring Manual", "Cuíca Manual"]}
ITEM_MOLA_SISTEMA_FREIO_IDX = 12

PERGUNTAS_EIXO = [
    "Etiqueta do produto – As informações estão corretas / legíveis conforme modelo e gravação do eixo?",
    "Placa do Inmetro está correta / fixada e legível? Número corresponde à viga? Gravação do número de série da viga está legível e pintada?",
    "Etiqueta do ABS está conforme? Com número de série compatível ao da viga? Teste do ABS está aprovado?",
    "Rodagem – tipo correto? Especifique o modelo",
    "Graxeiras e Anéis elásticos estão em perfeito estado?",
    "Sistema de atuação correto? Springs ou cuícas em perfeitas condições? Especifique o modelo:",
    "Catraca do freio correta? Especifique modelo",
    "Tampa do cubo correta, livre de avarias e pintura nos critérios? As tampas dos cubos dos ambos os lados são iguais?",
    "Pintura do eixo livre de oxidação, isento de escorrimento na pintura, pontos sem tinta e camada conforme padrão?",
    "Os cordões de solda do eixo estão conformes?",
]
ITEM_KEYS_EIXO = {
    1: "ETIQUETA",
    2: "PLACA_IMETRO E NÚMERO DE SÉRIE",
    3: "TESTE_ABS",
    4: "RODAGEM_MODELO",
    5: "GRAXEIRAS E ANÉIS ELÁSTICOS",
    6: "SISTEMA_ATUACAO",
    7: "CATRACA_FREIO",
    8: "TAMPA_CUBO",
    9: "PINTURA_EIXO",
    10: "SOLDA",
}
OPCOES_MODELOS_EIXO = {
    4: ["", "Single", "Aço", "Alumínio", "N/A"],
    6: ["", "Spring", "Cuíca", "N/A"],
    7: ["", "Automático", "Manual", "N/A"],
    10: ["", "Conforme", "Respingo", "Falta de cordão", "Porosidade", "Falta de Fusão"],
}
ITENS_OBS_OBRIGATORIA_EIXO = {4, 6, 7, 10}

def is_mola(tipo_producao):
    return _normaliza_codigo(tipo_producao).upper() == "MOLA"

def linha_atual_app():
    try:
        app = App.get_running_app()
        return _normaliza_codigo(getattr(app, "linha", "MANGA_PNM")).upper() or "MANGA_PNM"
    except Exception:
        return "MANGA_PNM"


def is_eixo(tipo_producao):
    tipo = _normaliza_codigo(tipo_producao).upper()
    return tipo in {"EIXO", "EIXOS"}


def perguntas_por_tipo(tipo_producao):
    tipo = _normaliza_codigo(tipo_producao).upper()
    if tipo == "MOLA":
        return list(PERGUNTAS_MOLA)
    if is_eixo(tipo):
        return list(PERGUNTAS_EIXO)
    perguntas = list(PERGUNTAS_MANGA_PNM_BASE)
    if tipo == "MANGA":
        perguntas.append("A medida do entre centro dos braços estão conforme especificado na etiqueta? Informe:")
        perguntas.append("Grau do Manga conforme etiqueta do produto? Escreva qual o Grau:")
        perguntas.append("Qual medida do BSAP encontrada?")
        perguntas.append("A presilha do ABS está devidamente fixada?")
        perguntas.append("A placa da caixa está devidamente fixada e compatível com mês, ano e tipo da caixa?")
    return perguntas


def item_keys_por_tipo(tipo_producao):
    tipo = _normaliza_codigo(tipo_producao).upper()
    if tipo == "MOLA":
        return ITEM_KEYS_MOLA
    if is_eixo(tipo):
        return ITEM_KEYS_EIXO
    return ITEM_KEYS_MANGA_PNM


def tabela_checklist_por_tipo(tipo_producao):
    tipo = _normaliza_codigo(tipo_producao).upper()
    if tipo == "MOLA":
        return "checklists_mola_detalhes"
    if is_eixo(tipo):
        return "checklists"
    return "checklists_manga_pnm_detalhes"


def carregar_apontamentos_hoje(limit=500, linha=None):
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    inicio_utc, fim_utc = _inicio_fim_hoje_utc()

    if linha == "MOLA":
        params = [
            ("select", "id,numero_serie,op,usuario,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.asc"),
        ]
        dados = supabase_get_all("apontamentos_mola", params, page_size=1000)
        for row in dados or []:
            row["tipo_producao"] = "MOLA"
        return dados

    if linha == "EIXO":
        params = [
            ("select", "id,numero_serie,op,tipo_producao,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.asc"),
        ]
        dados = supabase_get_all("apontamentos", params, page_size=1000)
        filtrados = []
        for row in dados or []:
            tipo_row = _normaliza_codigo(row.get("tipo_producao")).upper()
            if "EIXO" in tipo_row:
                row["tipo_producao"] = "EIXO"
                row.setdefault("usuario", "")
                filtrados.append(row)
        return filtrados

    params = [
        ("select", "id,numero_serie,op,tipo_producao,usuario,data_hora"),
        ("data_hora", f"gte.{inicio_utc}"),
        ("data_hora", f"lt.{fim_utc}"),
        ("order", "data_hora.asc"),
    ]
    return supabase_get_all("apontamentos_manga_pnm", params, page_size=1000)

def carregar_checklists_existentes(linha=None, limit=5000):
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    inicio_utc, fim_utc = _inicio_fim_hoje_utc()

    if linha == "MOLA":
        return supabase_get_all(
            "checklists_mola_detalhes",
            [
                ("select", "numero_serie,data_hora"),
                ("data_hora", f"gte.{inicio_utc}"),
                ("data_hora", f"lt.{fim_utc}"),
                ("order", "data_hora.desc"),
            ],
            page_size=1000,
        )

    if linha == "EIXO":
        return supabase_get_all(
            "checklists",
            [
                ("select", "numero_serie,data_hora,reinspecao"),
                ("data_hora", f"gte.{inicio_utc}"),
                ("data_hora", f"lt.{fim_utc}"),
                ("order", "data_hora.desc"),
            ],
            page_size=1000,
        )

    return supabase_get_all(
        "checklists_manga_pnm_detalhes",
        [
            ("select", "numero_serie,tipo_producao,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.desc"),
        ],
        page_size=1000,
    )

def carregar_pendentes_inspecao(linha=None):
    """Mantido para compatibilidade: retorna somente itens ainda não revisados."""
    return [item for item in carregar_itens_inspecao_dia(linha=linha) if not item.get("inspecionado")]



def carregar_itens_inspecao_dia(linha=None):
    """
    Retorna TODOS os apontamentos da janela operacional 06:00-02:00 na ordem de produção.
    - Itens ainda sem checklist: revisado=False e mostram botão Revisar.
    - Itens já salvos no Supabase: revisado=True e mostram OK, sem botão.
    """
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    apontamentos = carregar_apontamentos_hoje(linha=linha)
    checklists = carregar_checklists_existentes(linha=linha)

    feitos = set()
    for row in checklists or []:
        serie = _normaliza_codigo(row.get("numero_serie"))
        if linha == "MOLA":
            tipo = "MOLA"
        elif linha == "EIXO":
            tipo = "EIXO"
        else:
            tipo = _normaliza_codigo(row.get("tipo_producao")).upper()
        if serie:
            feitos.add((serie, tipo))

    itens = []
    vistos = set()
    for row in apontamentos or []:
        serie = _normaliza_codigo(row.get("numero_serie"))
        if linha == "MOLA":
            tipo = "MOLA"
        elif linha == "EIXO":
            tipo = "EIXO"
        else:
            tipo = _normaliza_codigo(row.get("tipo_producao")).upper()
        if not serie:
            continue
        chave = (serie, tipo)
        if chave in vistos:
            continue
        vistos.add(chave)
        itens.append({
            "id": row.get("id"),
            "numero_serie": serie,
            "op": _normaliza_codigo(row.get("op")),
            "tipo_producao": tipo,
            "usuario": _normaliza_codigo(row.get("usuario")),
            "data_hora": row.get("data_hora"),
            "data_fmt": _fmt_data_local(row.get("data_hora")),
            "inspecionado": chave in feitos,
        })
    return itens




def carregar_apontamentos_periodo(linha=None, inicio_utc=None, fim_utc=None):
    """Busca apontamentos em período customizado, usado na aba PENDENTES antigos."""
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    if not inicio_utc or not fim_utc:
        inicio_utc, fim_utc = _inicio_fim_hoje_utc()

    if linha == "MOLA":
        params = [
            ("select", "id,numero_serie,op,usuario,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.asc"),
        ]
        dados = supabase_get_all("apontamentos_mola", params, page_size=1000)
        for row in dados or []:
            row["tipo_producao"] = "MOLA"
        return dados

    if linha == "EIXO":
        params = [
            ("select", "id,numero_serie,op,tipo_producao,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.asc"),
        ]
        dados = supabase_get_all("apontamentos", params, page_size=1000)
        filtrados = []
        for row in dados or []:
            tipo_row = _normaliza_codigo(row.get("tipo_producao")).upper()
            if "EIXO" in tipo_row:
                row["tipo_producao"] = "EIXO"
                row.setdefault("usuario", "")
                filtrados.append(row)
        return filtrados

    params = [
        ("select", "id,numero_serie,op,tipo_producao,usuario,data_hora"),
        ("data_hora", f"gte.{inicio_utc}"),
        ("data_hora", f"lt.{fim_utc}"),
        ("order", "data_hora.asc"),
    ]
    return supabase_get_all("apontamentos_manga_pnm", params, page_size=1000)


def carregar_checklists_existentes_periodo(linha=None, inicio_utc=None, fim_utc=None):
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    if not inicio_utc or not fim_utc:
        inicio_utc, fim_utc = _inicio_fim_hoje_utc()

    if linha == "MOLA":
        return supabase_get_all(
            "checklists_mola_detalhes",
            [
                ("select", "numero_serie,data_hora"),
                ("data_hora", f"gte.{inicio_utc}"),
                ("data_hora", f"lt.{fim_utc}"),
                ("order", "data_hora.desc"),
            ],
            page_size=1000,
        )

    if linha == "EIXO":
        return supabase_get_all(
            "checklists",
            [
                ("select", "numero_serie,data_hora,reinspecao"),
                ("data_hora", f"gte.{inicio_utc}"),
                ("data_hora", f"lt.{fim_utc}"),
                ("order", "data_hora.desc"),
            ],
            page_size=1000,
        )

    return supabase_get_all(
        "checklists_manga_pnm_detalhes",
        [
            ("select", "numero_serie,tipo_producao,data_hora"),
            ("data_hora", f"gte.{inicio_utc}"),
            ("data_hora", f"lt.{fim_utc}"),
            ("order", "data_hora.desc"),
        ],
        page_size=1000,
    )


def carregar_itens_inspecao_periodo(linha=None, inicio_utc=None, fim_utc=None):
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    apontamentos = carregar_apontamentos_periodo(linha=linha, inicio_utc=inicio_utc, fim_utc=fim_utc)
    checklists = carregar_checklists_existentes_periodo(linha=linha, inicio_utc=inicio_utc, fim_utc=fim_utc)

    feitos = set()
    for row in checklists or []:
        serie = _normaliza_codigo(row.get("numero_serie"))
        if linha == "MOLA":
            tipo = "MOLA"
        elif linha == "EIXO":
            tipo = "EIXO"
        else:
            tipo = _normaliza_codigo(row.get("tipo_producao")).upper()
        if serie:
            feitos.add((serie, tipo))

    itens = []
    vistos = set()
    for row in apontamentos or []:
        serie = _normaliza_codigo(row.get("numero_serie"))
        if linha == "MOLA":
            tipo = "MOLA"
        elif linha == "EIXO":
            tipo = "EIXO"
        else:
            tipo = _normaliza_codigo(row.get("tipo_producao")).upper()
        if not serie:
            continue
        chave = (serie, tipo)
        if chave in vistos:
            continue
        vistos.add(chave)
        itens.append({
            "id": row.get("id"),
            "numero_serie": serie,
            "op": _normaliza_codigo(row.get("op")),
            "tipo_producao": tipo,
            "usuario": _normaliza_codigo(row.get("usuario")),
            "data_hora": row.get("data_hora"),
            "data_fmt": _fmt_data_local(row.get("data_hora")),
            "inspecionado": chave in feitos,
        })
    return itens


def carregar_pendentes_antigos_5dias(linha=None):
    inicio_utc, fim_utc = _inicio_fim_pendentes_antigos_utc(dias=5)
    itens = carregar_itens_inspecao_periodo(linha=linha, inicio_utc=inicio_utc, fim_utc=fim_utc)
    return [item for item in itens if not item.get("inspecionado")]


def _data_hora_dentro_janela_utc(valor, inicio_utc, fim_utc):
    """Retorna True quando a data/hora pertence à janela operacional informada."""
    if not valor:
        return False
    try:
        dt = datetime.datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        dt = dt.astimezone(datetime.timezone.utc)

        inicio = datetime.datetime.fromisoformat(str(inicio_utc).replace("Z", "+00:00"))
        fim = datetime.datetime.fromisoformat(str(fim_utc).replace("Z", "+00:00"))
        if inicio.tzinfo is None:
            inicio = inicio.replace(tzinfo=datetime.timezone.utc)
        if fim.tzinfo is None:
            fim = fim.replace(tzinfo=datetime.timezone.utc)

        return inicio.astimezone(datetime.timezone.utc) <= dt < fim.astimezone(datetime.timezone.utc)
    except Exception:
        return False


def carregar_itens_para_apontar(linha=None, dias=5, data_base=None):
    """
    Busca os itens da data operacional escolhida na aba APONTAR.

    A data representa a janela das 06:00 do dia selecionado até 02:00 do dia seguinte.
    Para a linha EIXO, somente OPs terminadas em 01 são disponibilizadas nessa aba.

    O parâmetro ``dias`` foi mantido apenas por compatibilidade com chamadas antigas.
    """
    linha_norm = _normaliza_codigo(linha or linha_atual_app()).upper()
    data_base = _parse_data_operacional(data_base or _data_base_operacional())
    inicio_utc, fim_utc = _janela_operacional_utc_por_data_base(data_base)

    itens = carregar_itens_inspecao_periodo(
        linha=linha_norm,
        inicio_utc=inicio_utc,
        fim_utc=fim_utc,
    )

    if linha_norm == "EIXO":
        itens = [
            item for item in itens
            if normalizar_op_totvs(item.get("op")).endswith("01")
        ]

    for item in itens:
        item["data_base_filtro"] = data_base.isoformat()
        item["eh_data_operacional_filtrada"] = True

    return itens

def carregar_retrabalho_aberto(linha=None):
    linha = _normaliza_codigo(linha or linha_atual_app()).upper()
    params = {
        "select": "*",
        "status_retrabalho": "in.(PENDENTE,REPROVADO_NOVAMENTE)",
        "order": "criado_em.asc",
        "limit": "5000",
    }
    if linha == "MOLA":
        params["tipo_producao"] = "eq.MOLA"
    elif linha == "EIXO":
        params["tipo_producao"] = "eq.EIXO"
    else:
        params["tipo_producao"] = "in.(MANGA,PNM)"
    return supabase_get_all(TABELA_RETRABALHO_CHECKLIST, list(params.items()), page_size=1000)


def agrupar_retrabalho_por_produto(rows):
    grupos = []
    mapa = {}
    for row in rows or []:
        chave = (
            _normaliza_codigo(row.get("numero_serie")),
            _normaliza_codigo(row.get("op")),
            _normaliza_codigo(row.get("tipo_producao")).upper(),
        )
        if chave not in mapa:
            mapa[chave] = {
                "numero_serie": chave[0],
                "op": chave[1],
                "tipo_producao": chave[2],
                "linha": row.get("linha"),
                "data_hora": row.get("criado_em"),
                "data_fmt": _fmt_data_local(row.get("criado_em")),
                "itens": [],
            }
            grupos.append(mapa[chave])
        mapa[chave]["itens"].append(row)
    return grupos



def _chave_fluxo(numero_serie, op, tipo_producao):
    return (
        _normaliza_codigo(numero_serie),
        _normaliza_codigo(op),
        _normaliza_codigo(tipo_producao).upper(),
    )


def enriquecer_itens_com_status_fluxo(itens, linha=None):
    """
    Complementa a lista com:
    - bloqueado_retrabalho: existe NC aberto;
    - apontado_totvs: status ENVIADO na fila_apontamento_totvs;
    - pode_apontar: checklist salvo, sem retrabalho aberto e ainda não apontado.

    A fila possui apontamento_id BIGINT. IDs UUID do EIXO são convertidos para
    uma chave BIGINT negativa e estável antes da consulta.
    """
    itens = list(itens or [])
    if not itens:
        return itens

    series = []
    chaves_fila = []
    chave_por_item = {}

    for item in itens:
        serie = _normaliza_codigo(item.get("numero_serie"))
        if serie and serie not in series:
            series.append(serie)

        aid_original = _normaliza_codigo(item.get("id") or item.get("apontamento_id"))
        chave = chave_apontamento_fila_totvs(aid_original)
        chave_por_item[id(item)] = chave
        if chave is not None and chave not in chaves_fila:
            chaves_fila.append(chave)

    retrabalho_aberto = set()
    for i in range(0, len(series), 200):
        lote = series[i:i + 200]
        if not lote:
            continue
        try:
            rows = supabase_get(
                TABELA_RETRABALHO_CHECKLIST,
                {
                    "select": "numero_serie,op,tipo_producao,status_retrabalho",
                    "numero_serie": f"in.({','.join(lote)})",
                    "status_retrabalho": "in.(PENDENTE,REPROVADO_NOVAMENTE)",
                    "limit": "5000",
                },
            )
        except Exception:
            rows = []
        for row in rows or []:
            retrabalho_aberto.add(
                _chave_fluxo(
                    row.get("numero_serie"),
                    row.get("op"),
                    row.get("tipo_producao"),
                )
            )

    fila_por_chave = {}
    filas_por_fluxo = {}
    apontados_chaves = set()
    apontados_fluxos = set()

    for i in range(0, len(chaves_fila), 200):
        lote = chaves_fila[i:i + 200]
        if not lote:
            continue
        try:
            filas = supabase_get(
                "fila_apontamento_totvs",
                {
                    "select": "id,apontamento_id,numero_serie,op,tipo_producao,status,ultimo_erro,resposta_api,data_hora,tentativas",
                    "apontamento_id": f"in.({','.join(str(x) for x in lote)})",
                    "order": "id.desc",
                    "limit": "5000",
                },
            )
        except Exception:
            filas = []

        for fila in filas or []:
            chave = chave_apontamento_fila_totvs(fila.get("apontamento_id"))
            fluxo = _chave_fluxo(
                fila.get("numero_serie"),
                fila.get("op"),
                fila.get("tipo_producao"),
            )

            if (
                normalizar_status_fila(fila.get("status")) == "enviado"
                and not fila_totvs_enviada_valida(fila)
            ):
                fila = marcar_fila_enviada_invalida_como_erro(
                    fila,
                    numero_serie=fila.get("numero_serie"),
                    op=fila.get("op"),
                    tipo_producao=fila.get("tipo_producao"),
                    linha=linha,
                )

            if chave is not None and chave not in fila_por_chave:
                fila_por_chave[chave] = fila
            if fluxo not in filas_por_fluxo:
                filas_por_fluxo[fluxo] = fila

            if (
                normalizar_status_fila(fila.get("status")) == "enviado"
                and fila_totvs_enviada_valida(fila)
            ):
                if chave is not None:
                    apontados_chaves.add(chave)
                apontados_fluxos.add(fluxo)

    for i in range(0, len(series), 200):
        lote = series[i:i + 200]
        if not lote:
            continue
        try:
            filas = supabase_get(
                "fila_apontamento_totvs",
                {
                    "select": "id,apontamento_id,numero_serie,op,tipo_producao,status,ultimo_erro,resposta_api,data_hora,tentativas",
                    "numero_serie": f"in.({','.join(lote)})",
                    "order": "id.desc",
                    "limit": "5000",
                },
            )
        except Exception:
            filas = []

        for fila in filas or []:
            fluxo = _chave_fluxo(
                fila.get("numero_serie"),
                fila.get("op"),
                fila.get("tipo_producao"),
            )
            if fluxo not in filas_por_fluxo:
                filas_por_fluxo[fluxo] = fila
            if (
                normalizar_status_fila(fila.get("status")) == "enviado"
                and fila_totvs_enviada_valida(fila)
            ):
                apontados_fluxos.add(fluxo)

    for item in itens:
        fluxo = _chave_fluxo(
            item.get("numero_serie"),
            item.get("op"),
            item.get("tipo_producao"),
        )
        chave = chave_por_item.get(id(item))

        bloqueado = fluxo in retrabalho_aberto
        apontado = (
            (chave is not None and chave in apontados_chaves)
            or fluxo in apontados_fluxos
        )
        fila = fila_por_chave.get(chave) if chave is not None else None
        if not fila:
            fila = filas_por_fluxo.get(fluxo, {})

        item["bloqueado_retrabalho"] = bloqueado
        item["apontado_totvs"] = apontado
        item["ultimo_log_totvs"] = fila or {}
        item["pode_apontar"] = (
            bool(item.get("inspecionado"))
            and not bloqueado
            and not apontado
        )

    return itens


def salvar_checklist_supabase(item_apontamento, respostas, complementos, usuario):
    numero_serie = _normaliza_codigo(item_apontamento.get("numero_serie"))
    tipo_producao = _normaliza_codigo(item_apontamento.get("tipo_producao")).upper()
    op = normalizar_op_totvs(item_apontamento.get("op"))
    usuario = _normaliza_codigo(usuario) or "Operador_Logado"
    perguntas = perguntas_por_tipo(tipo_producao)
    keys = item_keys_por_tipo(tipo_producao)
    registros = []

    if is_eixo(tipo_producao):
        reprovado = any(status_emoji_para_texto(respostas.get(idx)) == "Não Conforme" for idx in range(1, len(perguntas) + 1))
        data_hora_eixo = _agora_utc_iso()
        rastreio_esq = normalizar_texto(complementos.get("RASTREIO_ESQ", "")) or "-"
        rastreio_dir = normalizar_texto(complementos.get("RASTREIO_DIR", "")) or "-"
        registros.append({
            "numero_serie": numero_serie,
            "item": "RASTREIO_CUBO",
            "status": "Informado",
            "observacoes": f"E:{rastreio_esq} / D:{rastreio_dir}",
            "inspetor": usuario,
            "data_hora": data_hora_eixo,
            "produto_reprovado": "Sim" if reprovado else "Não",
            "reinspecao": "Não",
        })
        for idx, _pergunta in enumerate(perguntas, start=1):
            emoji = respostas.get(idx)
            item_final = keys.get(idx, f"ITEM_{idx}")
            comp = normalizar_texto(complementos.get(idx, ""))
            registros.append({
                "numero_serie": numero_serie,
                "item": item_final,
                "status": status_emoji_para_texto(emoji),
                "observacoes": comp or "",
                "inspetor": usuario,
                "data_hora": data_hora_eixo,
                "produto_reprovado": "Sim" if reprovado else "Não",
                "reinspecao": "Não",
            })
        return supabase_post("checklists", registros)

    for idx, _pergunta in enumerate(perguntas, start=1):
        emoji = respostas.get(idx)
        item_final = keys.get(idx, f"ITEM_{idx}")
        comp = normalizar_texto(complementos.get(idx, ""))
        if is_mola(tipo_producao):
            registros.append({"numero_serie": numero_serie, "op": op, "usuario": usuario, "data_hora": _agora_utc_iso(), "item": item_final, "status": status_emoji_para_texto(emoji), "observacao": comp or None})
        else:
            if comp:
                item_final = f"{item_final} - {comp}"
            registros.append({"numero_serie": numero_serie, "tipo_producao": tipo_producao, "item": item_final, "status": status_emoji_para_texto(emoji), "usuario": usuario, "data_hora": _agora_utc_iso()})
    return supabase_post(tabela_checklist_por_tipo(tipo_producao), registros)


def complemento_config(tipo_producao, idx):
    tipo = _normaliza_codigo(tipo_producao).upper()
    if tipo == "MOLA":
        if idx in OPCOES_SISTEMA_FREIO_MOLA:
            return "spinner", OPCOES_SISTEMA_FREIO_MOLA[idx], "Selecione o sistema de freio pedido pela etiqueta."
        if idx in ITENS_OBS_OBRIGATORIA_MOLA:
            return "texto", None, "Obrigatório: informe valor / tipo / dimensão."
        return "", None, ""
    if is_eixo(tipo):
        if idx in OPCOES_MODELOS_EIXO:
            return "spinner", OPCOES_MODELOS_EIXO[idx], "Selecione o modelo quando aplicável."
        return "", None, ""
    if tipo == "MANGA" and idx == ITEM_MANGA_ENTRE_CENTRO_BRACOS_IDX:
        return "numero", None, "Obrigatório: informe numericamente a cota encontrada."
    if tipo == "MANGA" and idx == ITEM_MANGA_BSAP_IDX:
        return "numero", None, "Obrigatório: informe numericamente a medida do BSAP encontrada."
    if idx in OPCOES_MODELOS_MANGA_PNM:
        return "spinner", OPCOES_MODELOS_MANGA_PNM[idx], "Selecione o modelo quando aplicável."
    if idx in ITENS_SIM_NAO_MANGA_PNM:
        return "spinner", ["", "Sim", "Não"], "Selecione Sim ou Não quando aplicável."
    if idx in ITENS_TEXTO_MANGA_PNM:
        return "texto", None, "Digite o complemento quando aplicável."
    return "", None, ""



class BaseScreen(Screen):
    def on_touch_down(self, touch):
        app = App.get_running_app()
        if app and hasattr(app, "register_activity"):
            app.register_activity()
        return super().on_touch_down(touch)


class Card(BoxLayout):
    def __init__(self, bg=CARD_BG, border=CARD_BORDER, radius=18, **kwargs):
        super().__init__(**kwargs)
        self._bg = bg
        self._border = border
        self._radius = radius
        with self.canvas.before:
            self._bg_color = Color(*self._bg)
            self._bg_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
            self._border_color = Color(*self._border)
            self._border_line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.1)
        self.bind(pos=self._update_card, size=self._update_card)

    def _update_card(self, *_):
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size
        self._border_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)


class GradientCard(BoxLayout):
    def __init__(self, top_color=HEADER_TOP, bottom_color=HEADER_BOTTOM, border=FIELD_BORDER, radius=18, **kwargs):
        super().__init__(**kwargs)
        self._radius = radius
        self._texture = make_vertical_gradient_texture(top_color, bottom_color)
        with self.canvas.before:
            self._color = Color(1, 1, 1, 1)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4, texture=self._texture)
            self._border_color = Color(*border)
            self._border_line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.1)
        self.bind(pos=self._update_rect, size=self._update_rect)

    def _update_rect(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._border_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)


class StyledButton(Button):
    def __init__(self, text="", primary=True, **kwargs):
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(48))
        super().__init__(text=text, background_normal="", background_down="", background_color=(0, 0, 0, 0), color=TEXT_LIGHT, **kwargs)
        self._radius = 16
        top, bottom, border = (BUTTON_TOP, BUTTON_BOTTOM, FIELD_BORDER) if primary else (BUTTON_SECONDARY_TOP, BUTTON_SECONDARY_BOTTOM, (0.38, 0.45, 0.56, 1))
        self._texture = make_vertical_gradient_texture(top, bottom)
        with self.canvas.before:
            self._c = Color(1, 1, 1, 1)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4, texture=self._texture)
            self._bc = Color(*border)
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.1)
        self.bind(pos=self._update_btn, size=self._update_btn)

    def _update_btn(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)


class StyledInput(TextInput):
    def __init__(self, hint="", navy=False, **kwargs):
        # Campos de complemento das perguntas precisam ficar com leitura forte no Android.
        # Em alguns tablets o TextInput nativo ignora/clareia foreground_color.
        # Por isso, para navy=False, escondemos o texto nativo e desenhamos uma camada
        # preta por cima, mantendo o valor real em self.text para salvar no Supabase/PDF.
        kwargs.setdefault("input_type", "text")
        kwargs.setdefault("keyboard_suggestions", False)
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(46))
        kwargs.setdefault("padding", [dp(14), dp(12), dp(14), dp(12)])

        self._navy = navy
        self._mirror_enabled = not bool(navy)
        self._radius = 16
        self._texture = make_vertical_gradient_texture(FIELD_TOP, FIELD_BOTTOM)
        self._display_pad_x = dp(14)

        native_fg = TEXT_LIGHT if navy else (0, 0, 0, 0)
        native_disabled_fg = (1, 1, 1, 0.85) if navy else (0, 0, 0, 0)
        native_hint = (0.92, 0.96, 1, 1) if navy else (0, 0, 0, 0)

        super().__init__(
            multiline=False,
            hint_text=hint,
            foreground_color=native_fg,
            disabled_foreground_color=native_disabled_fg,
            hint_text_color=native_hint,
            cursor_color=(1, 1, 1, 1) if navy else (0, 0, 0, 1),
            selection_color=(1, 1, 1, 0.25) if navy else (0.2, 0.4, 0.8, 0.35),
            background_color=(0, 0, 0, 0),
            background_normal="",
            background_active="",
            write_tab=False,
            **kwargs,
        )

        with self.canvas.before:
            if self._navy:
                self._fill_color = Color(1, 1, 1, 1)
                self._fill_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4, texture=self._texture)
                self._border_color = Color(*FIELD_BORDER)
            else:
                self._fill_color = Color(1, 1, 1, 1)
                self._fill_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
                self._border_color = Color(*CARD_BORDER)
            self._border_line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.15)

        if self._mirror_enabled:
            with self.canvas.after:
                self._mirror_color = Color(0, 0, 0, 1)
                self._mirror_rect = RoundedRectangle(pos=self.pos, size=(0, 0), radius=[0, 0, 0, 0])
            self.bind(text=self._update_mirror_text)
            self.bind(hint_text=self._update_mirror_text)
            self.bind(pos=self._update_mirror_text)
            self.bind(size=self._update_mirror_text)
            self.bind(focus=self._update_mirror_text)
            self.bind(password=self._update_mirror_text)
            Clock.schedule_once(self._update_mirror_text, 0)

        self.bind(pos=self._update_bg, size=self._update_bg)

    def _mirror_value(self):
        txt = self.text or ""
        if txt:
            if getattr(self, "password", False):
                return "*" * len(txt), (0, 0, 0, 1)
            return txt, (0, 0, 0, 1)
        # Placeholder também em preto para não ficar apagado no tablet.
        return self.hint_text or "", (0, 0, 0, 1)

    def _update_mirror_text(self, *_):
        if not getattr(self, "_mirror_enabled", False):
            return
        try:
            txt, color = self._mirror_value()
            self._mirror_color.rgba = color
            if not txt:
                self._mirror_rect.texture = None
                self._mirror_rect.size = (0, 0)
                return

            label = CoreLabel(text=txt, font_size=self.font_size, color=color)
            label.refresh()
            texture = label.texture
            self._mirror_rect.texture = texture
            self._mirror_rect.pos = (self.x + self._display_pad_x, self.center_y - texture.height / 2)
            self._mirror_rect.size = texture.size
        except Exception:
            pass

    def _update_bg(self, *_):
        self._fill_rect.pos = self.pos
        self._fill_rect.size = self.size
        self._border_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)
        if getattr(self, "_mirror_enabled", False):
            self._update_mirror_text()


class LoginStyledInput(StyledInput):
    """
    Campo usado somente na tela inicial.
    Mantém o visual azul do app, mas desenha o texto/hint em branco por cima.
    Isso evita o texto azul/baixo contraste no login sem voltar com o bug de duplicação
    dos campos do checklist, porque os campos das perguntas continuam usando StyledInput normal.
    """
    def __init__(self, hint="", **kwargs):
        kwargs.setdefault("navy", True)
        super().__init__(hint, **kwargs)

        # Esconde o texto nativo apenas nesta tela e desenha uma camada branca controlada.
        self.foreground_color = (1, 1, 1, 0)
        self.disabled_foreground_color = (1, 1, 1, 0)
        self.hint_text_color = (1, 1, 1, 0)
        self._login_pad_x = dp(14)

        with self.canvas.after:
            self._login_text_color = Color(1, 1, 1, 1)
            self._login_text_rect = RoundedRectangle(pos=self.pos, size=(0, 0), radius=[0, 0, 0, 0])

        self.bind(text=self._update_login_text)
        self.bind(hint_text=self._update_login_text)
        self.bind(pos=self._update_login_text)
        self.bind(size=self._update_login_text)
        self.bind(focus=self._update_login_text)
        Clock.schedule_once(self._update_login_text, 0)

    def _texto_visivel_login(self):
        if self.text:
            if getattr(self, "password", False):
                return "*" * len(self.text), (1, 1, 1, 1)
            return self.text, (1, 1, 1, 1)
        return self.hint_text or "", (1, 1, 1, 0.92)

    def _update_login_text(self, *_):
        try:
            txt, color = self._texto_visivel_login()
            self._login_text_color.rgba = color
            if not txt:
                self._login_text_rect.texture = None
                self._login_text_rect.size = (0, 0)
                return

            label = CoreLabel(text=txt, font_size=self.font_size, color=color)
            label.refresh()
            texture = label.texture
            self._login_text_rect.texture = texture
            self._login_text_rect.pos = (self.x + self._login_pad_x, self.center_y - texture.height / 2)
            self._login_text_rect.size = texture.size
        except Exception:
            pass


class StyledSpinner(Spinner):
    def __init__(self, navy=False, **kwargs):
        super().__init__(background_normal="", background_down="", background_color=(0, 0, 0, 0), color=TEXT_LIGHT if navy else TEXT_DARK, **kwargs)
        self.bold = True if navy else False
        self._radius = 16
        self._texture = make_vertical_gradient_texture(FIELD_TOP, FIELD_BOTTOM)
        with self.canvas.before:
            if navy:
                self._fill_color = Color(1, 1, 1, 1)
                self._fill_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4, texture=self._texture)
                self._border_color = Color(*FIELD_BORDER)
            else:
                self._fill_color = Color(1, 1, 1, 1)
                self._fill_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
                self._border_color = Color(*CARD_BORDER)
            self._border_line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.15)
        self.bind(pos=self._update_bg, size=self._update_bg)

    def _update_bg(self, *_):
        self._fill_rect.pos = self.pos
        self._fill_rect.size = self.size
        self._border_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)


class StatusBox(BoxLayout):
    text = StringProperty("")
    def __init__(self, **kwargs):
        texto_inicial = kwargs.pop("text", "")
        super().__init__(orientation="vertical", **kwargs)
        self.text = texto_inicial
        self._radius = 16
        with self.canvas.before:
            self._fill = Color(1, 1, 1, 1)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
            self._bc = Color(*CARD_BORDER)
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.15)
        self.lbl = Label(text=self.text, color=TEXT_DARK, halign="left", valign="middle", padding=(dp(10), dp(8)))
        self.lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.add_widget(self.lbl)
        self.bind(pos=self._update_bg, size=self._update_bg)
        self.bind(text=self._update_text)

    def _update_bg(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)

    def _update_text(self, *_):
        self.lbl.text = self.text or ""


class ApiStatusBox(BoxLayout):
    """Caixa maior e rolável usada somente para o retorno do apontamento TOTVS."""
    text = StringProperty("")

    def __init__(self, **kwargs):
        texto_inicial = kwargs.pop("text", "")
        super().__init__(orientation="vertical", **kwargs)
        self.text = texto_inicial
        self._radius = 16

        with self.canvas.before:
            self._fill = Color(1, 1, 1, 1)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
            self._bc = Color(*CARD_BORDER)
            self._line = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius),
                width=1.15,
            )

        self.scroll = ScrollView(
            do_scroll_x=False,
            do_scroll_y=True,
            bar_width=dp(5),
            scroll_type=["bars", "content"],
        )
        self.lbl = Label(
            text=self.text,
            color=TEXT_DARK,
            halign="left",
            valign="top",
            padding=(dp(10), dp(8)),
            size_hint_y=None,
            font_size="13sp",
        )
        self.lbl.bind(width=self._ajustar_largura_texto)
        self.lbl.bind(texture_size=self._ajustar_altura_texto)
        self.scroll.add_widget(self.lbl)
        self.add_widget(self.scroll)

        self.bind(pos=self._update_bg, size=self._update_bg)
        self.bind(text=self._update_text)
        Clock.schedule_once(self._sincronizar_texto, 0)

    def _update_bg(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (
            self.x,
            self.y,
            self.width,
            self.height,
            self._radius,
        )

    def _ajustar_largura_texto(self, inst, largura):
        inst.text_size = (max(dp(40), largura - dp(20)), None)

    def _ajustar_altura_texto(self, inst, texture_size):
        inst.height = max(dp(42), texture_size[1] + dp(18))

    def _sincronizar_texto(self, *_):
        self.lbl.text_size = (max(dp(40), self.scroll.width - dp(20)), None)
        self.lbl.texture_update()
        self._ajustar_altura_texto(self.lbl, self.lbl.texture_size)
        self.scroll.scroll_y = 1

    def _update_text(self, *_):
        self.lbl.text = self.text or ""
        Clock.schedule_once(self._sincronizar_texto, 0)


class StatusSelectButton(Button):
    def __init__(self, label, value, normal_color, **kwargs):
        super().__init__(
            text=label,
            background_normal="",
            background_down="",
            background_color=(0, 0, 0, 0),
            color=TEXT_DARK,
            font_size="12sp",
            bold=True,
            size_hint_x=None,
            width=dp(116),
            size_hint_y=None,
            height=dp(44),
            **kwargs
        )
        self.value = value
        self.normal_color = normal_color
        self._radius = 12
        with self.canvas.before:
            self._fill = Color(1, 1, 1, 1)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius] * 4)
            self._bc = Color(*normal_color)
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._radius), width=1.2)
        self.bind(pos=self._update, size=self._update)

    def set_selected(self, selected):
        if selected:
            self._fill.rgba = self.normal_color
            self._line.width = 2.4
            self.color = (1, 1, 1, 1)
        else:
            self._fill.rgba = (1, 1, 1, 1)
            self._line.width = 1.2
            self.color = TEXT_DARK

    def _update(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius)


class QuestionCard(Card):
    def __init__(self, idx, pergunta, on_change, tipo_producao="MANGA", **kwargs):
        super().__init__(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None, height=dp(150), bg=CARD_BG, border=CARD_BORDER, **kwargs)
        self.idx = idx
        self.tipo_producao = _normaliza_codigo(tipo_producao).upper()
        self.on_change = on_change
        self.complement_widget = None
        self.confirmacao_estrutura = self.tipo_producao == "MOLA" and idx in (4, 5, 12)
        self.referencia_completa = ""
        self.referencia_disponivel = False
        lbl = Label(text=f"{idx}. {pergunta}", color=TEXT_DARK, bold=True, halign="left", valign="top", size_hint_y=None, height=dp(48))
        lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.add_widget(lbl)
        row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(44))
        if self.confirmacao_estrutura:
            titulos = {4: "Grampo montado conforme a estrutura?", 5: "Feixe de mola montado conforme a estrutura?", 12: "Sistema de freio montado conforme a estrutura?"}
            lbl.text = f"{idx}. {titulos[idx]}"
            lbl.bind(size=lambda w, v: setattr(w, "text_size", (max(1, v[0]), None)))
            lbl.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(48), v[1] + dp(6))))
            self.buttons = {"✅": StatusSelectButton("CONFORME", "✅", SUCCESS), "❌": StatusSelectButton("NÃO CONF.", "❌", ERROR), "🟡": StatusSelectButton("N/A", "🟡", WARNING)}
            self.buttons["✅"].disabled = True
            for emoji, button in self.buttons.items():
                button.bind(on_release=lambda inst, e=emoji: self.select(e))
                row.add_widget(button)
            self.referencia_lbl = Label(text="Aguardando referência da estrutura...", color=TEXT_DARK, font_size="14sp", size_hint_y=None, height=dp(32), halign="left", valign="top")
            self.referencia_lbl.bind(width=lambda w, v: setattr(w, "text_size", (max(1, v), None)))
            self.referencia_lbl.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(32), v[1] + dp(6))))
            self.add_widget(self.referencia_lbl)
            self.add_widget(row)
            self.bind(minimum_height=self.setter("height"))
            return
        self.buttons = {"✅": StatusSelectButton("CONFORME", "✅", SUCCESS), "❌": StatusSelectButton("NÃO CONF.", "❌", ERROR), "🟡": StatusSelectButton("N/A", "🟡", WARNING)}
        self.buttons["✅"].bind(on_release=lambda *_: self.select("✅"))
        self.buttons["❌"].bind(on_release=lambda *_: self.select("❌"))
        self.buttons["🟡"].bind(on_release=lambda *_: self.select("🟡"))
        row.add_widget(self.buttons["✅"]); row.add_widget(self.buttons["❌"]); row.add_widget(self.buttons["🟡"]); row.add_widget(Label(size_hint_x=0.04))
        tipo_widget, valores, dica = complemento_config(self.tipo_producao, idx)
        if tipo_widget == "spinner":
            self.complement_widget = StyledSpinner(text="", values=valores, size_hint_y=None, height=dp(42), navy=False)
            row.add_widget(self.complement_widget)
        elif tipo_widget == "texto":
            hint = "Informe valor / tipo / dimensão" if self.tipo_producao == "MOLA" else "Complemento"
            self.complement_widget = StyledInput(hint, size_hint_y=None, height=dp(42), navy=False)
            row.add_widget(self.complement_widget)
        elif tipo_widget == "numero":
            self.complement_widget = StyledInput(
                "Informe cota medida",
                input_type="number",
                keyboard_suggestions=False,
                size_hint_y=None,
                height=dp(42),
                navy=False,
            )
            row.add_widget(self.complement_widget)
        else:
            row.add_widget(Label())
        self.add_widget(row)
        self.add_widget(Label(text=dica, color=TEXT_MUTED, font_size="12sp", halign="left", valign="middle", size_hint_y=None, height=dp(22)))
    def select(self, emoji):
        for key, btn in self.buttons.items():
            btn.set_selected(key == emoji)
        if callable(self.on_change):
            self.on_change(self.idx, emoji)
    def get_complemento(self):
        if self.confirmacao_estrutura:
            return self.referencia_completa or "Referência da estrutura não verificada"
        if not self.complement_widget:
            return ""
        return normalizar_texto(self.complement_widget.text)



def login_form_label(text):
    lbl = Label(
        text=text,
        color=TEXT_DARK,
        halign="left",
        valign="middle",
        size_hint_y=None,
        height=dp(22),
    )
    lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
    return lbl

class LoginScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        outer = BoxLayout(orientation="vertical", padding=dp(18), spacing=dp(10))
        self.add_widget(outer)
        outer.add_widget(Label(size_hint_y=None, height=dp(10)))

        wrap = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(700))
        outer.add_widget(wrap)
        wrap.add_widget(Label(size_hint_x=0.10))
        center_col = BoxLayout(orientation="vertical", size_hint_x=0.80, spacing=dp(14))
        wrap.add_widget(center_col)
        wrap.add_widget(Label(size_hint_x=0.10))

        header = GradientCard(orientation="vertical", size_hint_y=None, height=dp(120), padding=dp(18), spacing=dp(4))
        center_col.add_widget(header)
        header.add_widget(Label(text="Checklist de Revisão", font_size="28sp", color=TEXT_LIGHT, bold=True))
        header.add_widget(Label(text="Login TOTVS | MANGA / PNM / MOLA / EIXO", font_size="16sp", color=(0.92, 0.96, 1, 1), bold=True))

        form = Card(orientation="vertical", padding=dp(18), spacing=dp(12), size_hint_y=None, height=dp(560))
        center_col.add_widget(form)

        cfg_login = carregar_config_local()
        ultima_linha = normalizar_texto(cfg_login.get("ultima_linha", "MANGA_PNM")).upper() or "MANGA_PNM"
        if ultima_linha not in ["MANGA_PNM", "MOLA", "EIXO"]:
            ultima_linha = "MANGA_PNM"

        ultimo_usuario = (
            normalizar_texto(cfg_login.get("ultimo_usuario_totvs", ""))
            or normalizar_texto(cfg_login.get("ultimo_usuario", ""))
        )

        form.add_widget(login_form_label("Linha"))
        self.linha = StyledSpinner(
            text=ultima_linha,
            values=["MANGA_PNM", "MOLA", "EIXO"],
            size_hint_y=None,
            height=dp(46),
            navy=True,
        )
        form.add_widget(self.linha)

        form.add_widget(login_form_label("Usuário TOTVS"))
        self.totvs_user = LoginStyledInput("Usuário TOTVS", input_type="text", keyboard_suggestions=False)
        self.totvs_user.text = ultimo_usuario
        form.add_widget(self.totvs_user)

        form.add_widget(login_form_label("Senha TOTVS"))
        senha_box = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(46))
        self.totvs_pass = LoginStyledInput("Senha TOTVS", input_type="text", keyboard_suggestions=False, password=True)
        self.totvs_pass.text = ""
        senha_box.add_widget(self.totvs_pass)
        self.btn_toggle_senha = StyledButton("Mostrar", primary=False, size_hint_x=None, width=dp(110), height=dp(46))
        self.btn_toggle_senha.bind(on_release=lambda *_: self.toggle_password())
        senha_box.add_widget(self.btn_toggle_senha)
        form.add_widget(senha_box)

        form.add_widget(login_form_label("Pasta padrão para fotos e PDFs"))
        pasta_row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(46))
        self.pasta_padrao = LoginStyledInput(
            "Ex.: C:\\Checklists ou /storage/emulated/0/Documents/Checklists",
            input_type="text",
            keyboard_suggestions=False,
        )
        self.pasta_padrao.text = cfg_login.get("pasta_padrao", "") or str(pasta_base_documentos())
        btn_pasta = StyledButton("Escolher", primary=False, size_hint_x=None, width=dp(110), height=dp(46))
        btn_pasta.bind(on_release=lambda *_: self.escolher_pasta())
        pasta_row.add_widget(self.pasta_padrao)
        pasta_row.add_widget(btn_pasta)
        form.add_widget(pasta_row)

        self.status = Label(text="", size_hint_y=None, height=dp(42), color=WARNING, halign="left", valign="middle")
        self.status.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        form.add_widget(self.status)

        btn = StyledButton("Entrar", primary=True)
        btn.bind(on_release=lambda *_: self.entrar())
        form.add_widget(btn)
        outer.add_widget(Label())

    def on_pre_enter(self, *args):
        Window.softinput_mode = "below_target"
        cfg_login = carregar_config_local()
        ultima_linha = normalizar_texto(cfg_login.get("ultima_linha", self.linha.text or "MANGA_PNM")).upper() or "MANGA_PNM"
        if ultima_linha in ["MANGA_PNM", "MOLA", "EIXO"]:
            self.linha.text = ultima_linha
        ultimo_usuario = (
            normalizar_texto(cfg_login.get("ultimo_usuario_totvs", ""))
            or normalizar_texto(cfg_login.get("ultimo_usuario", self.totvs_user.text or ""))
        )
        if ultimo_usuario:
            self.totvs_user.text = ultimo_usuario
        if cfg_login.get("pasta_padrao"):
            self.pasta_padrao.text = cfg_login.get("pasta_padrao")
        self.totvs_pass.text = ""
        Clock.schedule_once(lambda dt: self.force_focus_login(), 0.15)

    def on_enter(self, *args):
        Window.softinput_mode = "below_target"
        Clock.schedule_once(lambda dt: self.force_focus_login(), 0.20)

    def force_focus_login(self):
        campo = self.totvs_user if not normalizar_texto(self.totvs_user.text) else self.totvs_pass
        campo.focus = False
        self._forcar_foco_repetido(campo, 0)

    def _forcar_foco_repetido(self, campo, tentativa):
        campo.focus = True
        if tentativa < 8:
            Clock.schedule_once(lambda dt: self._forcar_foco_repetido(campo, tentativa + 1), 0.20)

    def toggle_password(self):
        self.totvs_pass.password = not self.totvs_pass.password
        self.btn_toggle_senha.text = "Ocultar" if not self.totvs_pass.password else "Mostrar"
        Clock.schedule_once(lambda dt: self.force_focus_login(), 0.05)

    def show_status(self, msg):
        self.status.text = msg

    def escolher_pasta(self):
        """
        No Android não existe tkinter. Por isso o botão define automaticamente
        uma pasta pública em Documents/Checklists. No Windows, mantém o seletor nativo.
        """
        try:
            from android.storage import primary_external_storage_path
            base = primary_external_storage_path()
            caminho = str(Path(base) / "Documents" / "Checklists")
            Path(caminho).mkdir(parents=True, exist_ok=True)
            self.pasta_padrao.text = caminho
            self.status.text = f"Pasta definida automaticamente\n{caminho}"
            return
        except Exception:
            pass

        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            caminho = filedialog.askdirectory(title="Escolha a pasta padrão dos checklists")
            root.destroy()
            if caminho:
                self.pasta_padrao.text = caminho
                self.status.text = f"Pasta selecionada: {caminho}"
                return
        except Exception:
            pass

        caminho = str(Path(getattr(App.get_running_app(), "user_data_dir", str(BASE_DIR))) / "checklists_fotos")
        Path(caminho).mkdir(parents=True, exist_ok=True)
        self.pasta_padrao.text = caminho
        self.status.text = f"Pasta padrão definida no app\n{caminho}"

    def entrar(self):
        linha = normalizar_texto(self.linha.text).upper() or "MANGA_PNM"
        user = normalizar_texto(self.totvs_user.text)
        password = normalizar_texto(self.totvs_pass.text)

        if not user or not password:
            self.status.text = "Informe usuário e senha do TOTVS."
            self.force_focus_login()
            return

        app = App.get_running_app()
        app.usuario = user
        app.totvs_user = user
        app.totvs_pass = password
        app._biblioteca_token = ""
        app._biblioteca_usuario = ""
        app.linha = linha
        app.pasta_padrao = normalizar_texto(self.pasta_padrao.text)

        salvar_config_local({
            "pasta_padrao": app.pasta_padrao,
            "ultimo_usuario": app.usuario,
            "ultimo_usuario_totvs": app.totvs_user,
            "ultima_linha": app.linha,
        })

        self.status.text = ""
        self.totvs_pass.text = ""
        app.register_activity()
        self.manager.current = "pendentes_hoje"


class PendentesScreen(BaseScreen):
    busy = BooleanProperty(False)

    def __init__(self, modo="HOJE", **kwargs):
        self.modo = _normaliza_codigo(modo).upper() or "HOJE"
        super().__init__(**kwargs)

        self.itens_visiveis = []
        self.selecionados = set()
        self._botoes_selecao = {}
        self.data_filtro = _data_base_operacional()

        outer = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        self.add_widget(outer)

        topo = GradientCard(
            orientation="vertical",
            size_hint_y=None,
            height=dp(132),
            padding=dp(12),
            spacing=dp(8),
        )
        outer.add_widget(topo)

        if self.modo == "HOJE":
            titulo = "Pendentes - Hoje"
        elif self.modo == "APONTAR":
            titulo = "Apontar no TOTVS"
        else:
            titulo = "Pendentes - 5 dias"

        self.lbl_title = Label(
            text=titulo,
            font_size="20sp",
            color=TEXT_LIGHT,
            bold=True,
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(30),
        )
        self.lbl_title.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.lbl_user = Label(
            text="",
            font_size="12sp",
            color=(0.86, 0.92, 0.98, 1),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(22),
        )
        self.lbl_user.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        topo.add_widget(self.lbl_title)
        topo.add_widget(self.lbl_user)

        nav = BoxLayout(orientation="horizontal", spacing=dp(6), size_hint_y=None, height=dp(50))
        btn_hoje = StyledButton("Hoje", primary=False, size_hint_x=1)
        btn_hoje.bind(on_release=lambda *_: setattr(self.manager, "current", "pendentes_hoje"))
        btn_antigos = StyledButton("Pendentes", primary=False, size_hint_x=1.15)
        btn_antigos.bind(on_release=lambda *_: setattr(self.manager, "current", "pendentes"))
        btn_retrabalho = StyledButton("Retrabalho", primary=False, size_hint_x=1.18)
        btn_retrabalho.bind(on_release=lambda *_: setattr(self.manager, "current", "retrabalho"))
        btn_apontar = StyledButton("Apontar", primary=False, size_hint_x=1.05)
        btn_apontar.bind(on_release=lambda *_: setattr(self.manager, "current", "apontar"))
        btn_refresh = StyledButton("Atualizar", primary=False, size_hint_x=1.05)
        btn_refresh.bind(on_release=lambda *_: self.refresh())
        btn_sair = StyledButton("Sair", primary=False, size_hint_x=0.80)
        btn_sair.bind(on_release=lambda *_: self.logout())

        nav.add_widget(btn_hoje)
        nav.add_widget(btn_antigos)
        nav.add_widget(btn_retrabalho)
        nav.add_widget(btn_apontar)
        nav.add_widget(btn_refresh)
        nav.add_widget(btn_sair)
        topo.add_widget(nav)

        # Filtro exclusivo da aba APONTAR.
        self.filtro_data_card = None
        self.input_data_filtro = None
        self.lbl_selecao = None
        self.btn_apontar_selecionados = None

        if self.modo == "APONTAR":
            filtro = Card(
                orientation="vertical",
                padding=dp(10),
                spacing=dp(7),
                size_hint_y=None,
                height=dp(112),
            )
            self.filtro_data_card = filtro
            outer.add_widget(filtro)

            linha_data = BoxLayout(orientation="horizontal", spacing=dp(7), size_hint_y=None, height=dp(44))
            lbl_data = Label(
                text="Data operacional:",
                color=TEXT_DARK,
                bold=True,
                halign="left",
                valign="middle",
                size_hint_x=0.20,
            )
            lbl_data.bind(size=lambda inst, val: setattr(inst, "text_size", val))

            btn_anterior = StyledButton("<", primary=False, size_hint_x=0.08, height=dp(42))
            btn_anterior.bind(on_release=lambda *_: self.alterar_data_filtro(-1))

            self.input_data_filtro = StyledInput(
                hint="DD/MM/AAAA",
                navy=False,
                text=_fmt_data_operacional(self.data_filtro),
                size_hint_x=0.25,
                height=dp(42),
            )

            btn_proximo = StyledButton(">", primary=False, size_hint_x=0.08, height=dp(42))
            btn_proximo.bind(on_release=lambda *_: self.alterar_data_filtro(1))

            btn_hoje_filtro = StyledButton("Hoje", primary=False, size_hint_x=0.14, height=dp(42))
            btn_hoje_filtro.bind(on_release=lambda *_: self.usar_data_operacional_atual())

            btn_filtrar = StyledButton("FILTRAR", primary=True, size_hint_x=0.20, height=dp(42))
            btn_filtrar.bind(on_release=lambda *_: self.aplicar_filtro_data())

            linha_data.add_widget(lbl_data)
            linha_data.add_widget(btn_anterior)
            linha_data.add_widget(self.input_data_filtro)
            linha_data.add_widget(btn_proximo)
            linha_data.add_widget(btn_hoje_filtro)
            linha_data.add_widget(btn_filtrar)
            filtro.add_widget(linha_data)

            linha_acoes = BoxLayout(orientation="horizontal", spacing=dp(7), size_hint_y=None, height=dp(44))
            self.lbl_selecao = Label(
                text="0 item(ns) selecionado(s)",
                color=TEXT_DARK,
                bold=True,
                halign="left",
                valign="middle",
                size_hint_x=0.42,
            )
            self.lbl_selecao.bind(size=lambda inst, val: setattr(inst, "text_size", val))

            btn_limpar = StyledButton("LIMPAR SELEÇÃO", primary=False, size_hint_x=0.22, height=dp(42))
            btn_limpar.bind(on_release=lambda *_: self.limpar_selecao())

            self.btn_apontar_selecionados = StyledButton(
                "APONTAR SELECIONADOS",
                primary=True,
                size_hint_x=0.36,
                height=dp(42),
            )
            self.btn_apontar_selecionados.bind(on_release=lambda *_: self.apontar_selecionados())

            linha_acoes.add_widget(self.lbl_selecao)
            linha_acoes.add_widget(btn_limpar)
            linha_acoes.add_widget(self.btn_apontar_selecionados)
            filtro.add_widget(linha_acoes)

        info = Card(
            orientation="vertical",
            padding=dp(10),
            spacing=dp(6),
            size_hint_y=None,
            height=dp(128),
        )
        outer.add_widget(info)
        self.status = ApiStatusBox(text="Carregando pendentes do dia...")
        info.add_widget(self.status)

        scroll = ScrollView(do_scroll_x=False)
        outer.add_widget(scroll)
        self.pendentes_box = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            spacing=dp(8),
            padding=[0, 0, 0, dp(12)],
        )
        self.pendentes_box.bind(minimum_height=self.pendentes_box.setter("height"))
        scroll.add_widget(self.pendentes_box)

    def on_pre_enter(self, *args):
        app = App.get_running_app()
        self.lbl_user.text = f"Usuário TOTVS: {app.totvs_user or app.usuario or '-'} | Linha: {app.linha or '-'}"
        if self.modo == "APONTAR" and self.input_data_filtro:
            if not normalizar_texto(self.input_data_filtro.text):
                self.data_filtro = _data_base_operacional()
                self.input_data_filtro.text = _fmt_data_operacional(self.data_filtro)
            self._atualizar_titulo_apontar()
        self.refresh()

    def logout(self):
        app = App.get_running_app()
        cfg = carregar_config_local()
        if app.totvs_user or app.usuario:
            cfg["ultimo_usuario"] = app.totvs_user or app.usuario
            cfg["ultimo_usuario_totvs"] = app.totvs_user or app.usuario
        if app.linha:
            cfg["ultima_linha"] = app.linha
        if app.pasta_padrao:
            cfg["pasta_padrao"] = app.pasta_padrao
        salvar_config_local(cfg)
        app.usuario = ""
        app.totvs_user = ""
        app.totvs_pass = ""
        app._biblioteca_token = ""
        self.manager.current = "login"

    def set_status(self, texto):
        self.status.text = texto

    def _atualizar_titulo_apontar(self):
        if self.modo != "APONTAR":
            return
        try:
            data_txt = _fmt_data_operacional(self.data_filtro)
        except Exception:
            data_txt = normalizar_texto(getattr(self.input_data_filtro, "text", "")) or "-"
        self.lbl_title.text = f"Apontar no TOTVS - {data_txt}"

    def aplicar_filtro_data(self):
        if self.busy:
            return
        try:
            self.data_filtro = _parse_data_operacional(self.input_data_filtro.text)
        except Exception as e:
            self.set_status(str(e))
            return
        self.input_data_filtro.text = _fmt_data_operacional(self.data_filtro)
        self.selecionados.clear()
        self._atualizar_titulo_apontar()
        self._atualizar_controles_selecao()
        self.refresh()

    def alterar_data_filtro(self, quantidade_dias):
        if self.busy:
            return
        try:
            base = _parse_data_operacional(self.input_data_filtro.text)
        except Exception:
            base = self.data_filtro or _data_base_operacional()
        self.data_filtro = base + datetime.timedelta(days=int(quantidade_dias))
        self.input_data_filtro.text = _fmt_data_operacional(self.data_filtro)
        self.selecionados.clear()
        self._atualizar_titulo_apontar()
        self._atualizar_controles_selecao()
        self.refresh()

    def usar_data_operacional_atual(self):
        if self.busy:
            return
        self.data_filtro = _data_base_operacional()
        self.input_data_filtro.text = _fmt_data_operacional(self.data_filtro)
        self.selecionados.clear()
        self._atualizar_titulo_apontar()
        self._atualizar_controles_selecao()
        self.refresh()

    def refresh(self):
        if self.busy:
            return

        if self.modo == "APONTAR":
            try:
                self.data_filtro = _parse_data_operacional(self.input_data_filtro.text)
                self.input_data_filtro.text = _fmt_data_operacional(self.data_filtro)
            except Exception as e:
                self.set_status(str(e))
                return

        self.busy = True
        if self.modo == "HOJE":
            self.set_status(
                f"Buscando revisões pendentes de HOJE na janela 06:00-02:00 da linha "
                f"{App.get_running_app().linha}..."
            )
        elif self.modo == "APONTAR":
            data_txt = _fmt_data_operacional(self.data_filtro)
            regra_eixo = " | somente OP final 01" if _normaliza_codigo(App.get_running_app().linha).upper() == "EIXO" else ""
            self.set_status(
                f"Buscando produtos liberados para APONTAR em {data_txt} "
                f"(janela 06:00-02:00), linha {App.get_running_app().linha}{regra_eixo}..."
            )
        else:
            self.set_status(
                f"Buscando PENDENTES antigos: últimos 5 dias, ignorando a janela de hoje, "
                f"linha {App.get_running_app().linha}..."
            )

        self.pendentes_box.clear_widgets()
        threading.Thread(target=self._worker_refresh, daemon=True).start()

    def _worker_refresh(self):
        try:
            app = App.get_running_app()
            if self.modo == "HOJE":
                itens = carregar_itens_inspecao_dia(linha=app.linha)
            elif self.modo == "APONTAR":
                itens = carregar_itens_para_apontar(
                    linha=app.linha,
                    data_base=self.data_filtro,
                )
            else:
                itens = carregar_pendentes_antigos_5dias(linha=app.linha)

            itens = enriquecer_itens_com_status_fluxo(itens, linha=app.linha)
            Clock.schedule_once(lambda dt: self._render_pendentes(itens), 0)
        except Exception as e:
            erro_msg = str(e)
            Clock.schedule_once(lambda dt, erro_msg=erro_msg: self._render_erro(erro_msg), 0)

    def _render_erro(self, erro):
        self.busy = False
        self.set_status(f"Erro ao carregar apontamentos: {erro}")

    def _render_pendentes(self, itens):
        self.busy = False
        self.pendentes_box.clear_widgets()
        self._botoes_selecao = {}

        if self.modo == "HOJE":
            itens_ordenados = [x for x in itens if not x.get("inspecionado")]
            if itens_ordenados:
                self.set_status(f"{len(itens_ordenados)} produto(s) aguardando revisão hoje.")
            else:
                self.set_status(
                    "✅ Nenhuma revisão pendente na janela de hoje. "
                    "Os produtos revisados e liberados ficam na aba APONTAR."
                )

        elif self.modo == "APONTAR":
            aguardando = [x for x in itens if x.get("pode_apontar")]
            historico_data = [x for x in itens if x.get("apontado_totvs")]
            itens_ordenados = aguardando + historico_data

            chaves_disponiveis = {self._key_item_lista(x) for x in aguardando}
            self.selecionados.intersection_update(chaves_disponiveis)

            data_txt = _fmt_data_operacional(self.data_filtro)
            regra_eixo = " Somente OPs terminadas em 01 são exibidas para EIXO." if _normaliza_codigo(App.get_running_app().linha).upper() == "EIXO" else ""
            if itens_ordenados:
                self.set_status(
                    f"Data operacional {data_txt} (06:00-02:00): "
                    f"{len(aguardando)} aguardando apontamento | "
                    f"{len(historico_data)} OK-APONTADO(s). "
                    "Selecione manualmente os produtos e use APONTAR SELECIONADOS."
                    f"{regra_eixo}"
                )
            else:
                self.set_status(
                    f"Nenhum produto liberado ou apontado na data operacional {data_txt}."
                    f"{regra_eixo}"
                )

        else:
            itens_ordenados = list(itens)
            if itens_ordenados:
                self.set_status(
                    f"{len(itens_ordenados)} pendente(s) antigo(s) sem revisão nos últimos 5 dias. "
                    "A janela de hoje foi ignorada."
                )
            else:
                self.set_status(
                    "Nenhum pendente antigo encontrado nos últimos 5 dias, ignorando a janela de hoje."
                )

        self.itens_visiveis = itens_ordenados
        self._atualizar_controles_selecao()

        if not itens_ordenados:
            return

        for item in itens_ordenados:
            revisado = bool(item.get("inspecionado"))
            apontado = bool(item.get("apontado_totvs"))
            retrabalho = bool(item.get("bloqueado_retrabalho"))
            pode_apontar = bool(item.get("pode_apontar"))

            card = Card(
                orientation="horizontal",
                padding=dp(12),
                spacing=dp(8),
                size_hint_y=None,
                height=dp(86),
            )

            if apontado:
                status_txt = "[color=339955][b]OK - APONTADO[/b][/color]"
            elif retrabalho:
                status_txt = "[color=D82222][b]RETRABALHO[/b][/color]"
            elif revisado:
                status_txt = "[color=339955][b]OK - REVISADO[/b][/color]"
            else:
                status_txt = "[color=D88C00][b]PENDENTE[/b][/color]"

            texto = (
                f"[b]Série:[/b] {item.get('numero_serie')}   {status_txt}\n"
                f"[b]OP:[/b] {item.get('op') or '-'}   "
                f"[b]Tipo:[/b] {item.get('tipo_producao') or '-'}   "
                f"[b]Hora:[/b] {item.get('data_fmt') or '-'}"
            )

            lbl = Label(
                text=texto,
                markup=True,
                color=TEXT_DARK,
                halign="left",
                valign="middle",
                size_hint_x=0.70,
            )
            lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            card.add_widget(lbl)

            if self.modo == "APONTAR":
                if pode_apontar:
                    chave = self._key_item_lista(item)
                    selecionado = chave in self.selecionados
                    btn = StyledButton(
                        "SELECIONADO ✓" if selecionado else "SELECIONAR",
                        primary=selecionado,
                        size_hint_x=0.30,
                        height=dp(54),
                    )
                    btn.bind(on_release=lambda _, x=item: self.alternar_selecao(x))
                    self._botoes_selecao[chave] = btn
                    card.add_widget(btn)
                else:
                    ok = Label(
                        text="OK",
                        color=SUCCESS,
                        bold=True,
                        font_size="18sp",
                        halign="center",
                        valign="middle",
                        size_hint_x=0.30,
                    )
                    ok.bind(size=lambda inst, val: setattr(inst, "text_size", val))
                    card.add_widget(ok)
            else:
                btn = StyledButton("Revisar", primary=True, size_hint_x=0.30, height=dp(54))
                btn.bind(on_release=lambda _, x=item: self.abrir_checklist(x))
                card.add_widget(btn)

            self.pendentes_box.add_widget(card)

    def _key_item_lista(self, item):
        return _chave_fluxo(
            item.get("numero_serie"),
            item.get("op"),
            item.get("tipo_producao"),
        )

    def alternar_selecao(self, item):
        if self.busy or not item.get("pode_apontar"):
            return
        chave = self._key_item_lista(item)
        if chave in self.selecionados:
            self.selecionados.remove(chave)
        else:
            self.selecionados.add(chave)
        self._atualizar_controles_selecao()

    def limpar_selecao(self):
        if self.busy:
            return
        self.selecionados.clear()
        self._atualizar_controles_selecao()

    def _atualizar_controles_selecao(self):
        if self.modo != "APONTAR":
            return

        quantidade = len(self.selecionados)
        if self.lbl_selecao:
            self.lbl_selecao.text = f"{quantidade} item(ns) selecionado(s)"
        if self.btn_apontar_selecionados:
            self.btn_apontar_selecionados.text = (
                f"APONTAR SELECIONADOS ({quantidade})"
                if quantidade
                else "APONTAR SELECIONADOS"
            )
            self.btn_apontar_selecionados.disabled = quantidade == 0 or self.busy

        for chave, btn in list(self._botoes_selecao.items()):
            selecionado = chave in self.selecionados
            btn.text = "SELECIONADO ✓" if selecionado else "SELECIONAR"

    def apontar_lote_a_partir(self, item):
        """Compatibilidade: aponta somente o item explicitamente escolhido."""
        if self.busy:
            return
        self.selecionados = {self._key_item_lista(item)}
        self._atualizar_controles_selecao()
        self.apontar_selecionados()

    def apontar_selecionados(self):
        if self.busy:
            return

        lote = [
            item for item in getattr(self, "itens_visiveis", [])
            if item.get("pode_apontar") and self._key_item_lista(item) in self.selecionados
        ]

        if not lote:
            self.set_status("Selecione pelo menos um produto OK-REVISADO para apontar.")
            return

        self.busy = True
        self._atualizar_controles_selecao()
        self.set_status(
            f"Apontando exatamente {len(lote)} produto(s) selecionado(s). "
            "Aguarde o retorno do TOTVS..."
        )
        threading.Thread(target=self._worker_apontar_lote, args=(lote,), daemon=True).start()

    def _worker_apontar_lote(self, lote):
        resultados = []
        try:
            app = App.get_running_app()
            usuario = app.usuario or app.totvs_user
            for idx, item in enumerate(lote or [], start=1):
                serie = _normaliza_codigo(item.get("numero_serie"))
                op = normalizar_op_totvs(item.get("op"))
                sucesso, detalhe = executar_apontamento_totvs_checklist(
                    item,
                    usuario,
                    origem="BOTAO_APONTAR_CHECKLIST",
                )
                status = "OK" if sucesso else "ERRO"
                detalhe_limpo = formatar_detalhe_retorno_lote(detalhe, max_chars=1000)
                resultados.append(
                    f"{idx}) Série {serie} | OP ENVIADA {op}\n"
                    f"Status TOTVS: {status}\n"
                    f"{detalhe_limpo}"
                )

            mensagem = "RESULTADO DO APONTAMENTO\n\n" + "\n\n".join(resultados)
            Clock.schedule_once(lambda dt, mensagem=mensagem: self._apontar_lote_ok(mensagem), 0)
        except Exception as e:
            erro_msg = str(e)
            Clock.schedule_once(lambda dt, erro_msg=erro_msg: self._apontar_lote_erro(erro_msg), 0)

    def _apontar_lote_ok(self, mensagem):
        self.busy = False
        self.selecionados.clear()
        self._atualizar_controles_selecao()
        self.set_status(mensagem)
        # Mantém o retorno do TOTVS visível por 1 minuto antes de atualizar a fila.
        Clock.schedule_once(lambda dt: self.refresh(), 60)

    def _apontar_lote_erro(self, erro):
        self.busy = False
        self._atualizar_controles_selecao()
        self.set_status(f"❌ Erro ao apontar lote: {erro}")

    def abrir_checklist(self, item):
        app = App.get_running_app()
        app.item_atual = item
        app.tela_origem_pendentes = self.name or "pendentes_hoje"
        self.manager.current = "checklist"


class ChecklistScreen(BaseScreen):
    busy = BooleanProperty(False)
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.question_cards = {}
        self.respostas = {}
        self.foto_local_path = ""
        self.lbl_foto = None
        self._foto_pendente_path = ""
        self.rastreio_esq_input = None
        self.rastreio_dir_input = None
        outer = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        self.add_widget(outer)
        topo = GradientCard(orientation="horizontal", size_hint_y=None, height=dp(94), padding=dp(16), spacing=dp(8))
        outer.add_widget(topo)
        left = BoxLayout(orientation="vertical")
        self.lbl_title = Label(text="Checklist de Revisão", font_size="22sp", color=TEXT_LIGHT, halign="left", valign="middle")
        self.lbl_title.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.lbl_info = Label(text="", font_size="13sp", color=(0.86, 0.92, 0.98, 1), halign="left", valign="middle")
        self.lbl_info.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        left.add_widget(self.lbl_title)
        left.add_widget(self.lbl_info)
        btn_voltar = StyledButton("Voltar", primary=False, size_hint_x=None, width=dp(100))
        btn_voltar.bind(on_release=lambda *_: self.voltar())
        topo.add_widget(left)
        topo.add_widget(btn_voltar)
        self._consulta_geracao = 0
        self._piscar_evento = None
        self._retry_produto = None
        produto_card = Card(orientation="vertical", padding=dp(10), spacing=dp(3), size_hint_y=None)
        produto_card.bind(minimum_height=produto_card.setter("height"))
        self.lbl_produto = Label(text="", color=TEXT_DARK, bold=True, font_size="16sp", size_hint_y=None, height=dp(26), halign="left", valign="middle")
        self.lbl_produto.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        self.lbl_produto.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(26), v[1] + dp(4))))
        self.lbl_descricao = Label(text="", color=TEXT_DARK, font_size="14sp", size_hint_y=None, height=dp(30), halign="left", valign="middle")
        self.lbl_descricao.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        self.lbl_descricao.shorten = False
        self.lbl_descricao.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(30), v[1] + dp(8))))
        self._descricao_produto_completa = ""
        btn_detalhes = StyledButton("Ver descrição completa", primary=False, size_hint_y=None, height=dp(32))
        btn_detalhes.bind(on_release=lambda *_: self._popup_referencia("Descrição do produto", self._descricao_produto_completa or "Não identificada."))
        self.lbl_invertido = Label(text="", color=ERROR, bold=True, font_size="30sp", size_hint_y=None, height=0, opacity=0)
        produto_card.add_widget(self.lbl_produto)
        produto_card.add_widget(self.lbl_descricao)
        produto_card.add_widget(self.lbl_invertido)
        self.lbl_montagem = Label(text="", color=TEXT_MUTED, bold=True, font_size="17sp", size_hint_y=None, height=dp(42), halign="left", valign="middle")
        self.lbl_montagem.bind(width=lambda w,v: setattr(w,"text_size",(max(1,v),None)))
        self.lbl_montagem.bind(texture_size=lambda w,v: setattr(w,"height",max(dp(42),v[1]+dp(10))))
        produto_card.add_widget(self.lbl_montagem)
        self.btn_montagem = StyledButton("VER AUTOCONTROLE E TORQUES", primary=False, size_hint_y=None, height=dp(44))
        self.btn_montagem.bind(on_release=lambda *_: self._popup_referencia("Registros da montagem", self._montagem_detalhes))
        btn_atualizar_montagem = StyledButton("Atualizar registros da montagem", primary=False, size_hint_y=None, height=dp(36))
        btn_atualizar_montagem.bind(on_release=lambda *_: self._consultar_montagem())
        produto_card.add_widget(btn_atualizar_montagem)
        produto_card.add_widget(self.btn_montagem)
        self._montagem_detalhes = "Aguardando consulta."
        self.btn_desenho = StyledButton("CONSULTAR DESENHO", size_hint_y=None, height=dp(44))
        self.btn_desenho.disabled = True
        self.btn_desenho.bind(on_release=lambda *_: self._abrir_desenho())
        produto_card.add_widget(self.btn_desenho)
        self._codigo_desenho = ""
        self._popup_desenho = None
        self.produto_card = produto_card
        legenda = Card(orientation="vertical", padding=dp(10), spacing=dp(4), size_hint_y=None, height=dp(72))
        outer.add_widget(legenda)
        self.status = StatusBox(text="Checklist CONFORME fecha como OK-REVISADO. Depois use APONTAR na lista.")
        legenda.add_widget(self.status)
        scroll = ScrollView(do_scroll_x=False)
        outer.add_widget(scroll)
        self.content = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(10), padding=[0, 0, 0, dp(14)])
        self.content.bind(minimum_height=self.content.setter("height"))
        scroll.add_widget(self.content)

    def on_pre_enter(self, *args):
        Window.softinput_mode = "below_target"
        self.montar_checklist()
        item = App.get_running_app().item_atual or {}
        mola = is_mola(item.get("tipo_producao"))
        if mola:
            self._consultar_produto(normalizar_op_totvs(item.get("op")))
            self._consultar_montagem()

    def on_pre_leave(self, *args):
        if self._popup_desenho is not None:
            self._popup_desenho.dismiss()
        self._consulta_geracao += 1
        if self._retry_produto is not None:
            self._retry_produto.cancel()
            self._retry_produto = None
        self._parar_alerta_produto()

    def _consultar_montagem(self):
        item = dict(App.get_running_app().item_atual or {})
        serie = _normaliza_codigo(item.get("numero_serie"))
        op = normalizar_op_totvs(item.get("op"))
        ident = item.get("id")
        self.lbl_montagem.text = "MONTAGEM: consultando..."
        self.lbl_montagem.color = TEXT_MUTED
        self._montagem_detalhes = "Aguardando consulta."
        def worker():
            try:
                rows = supabase_get("apontamentos_mola", {"select":"id,numero_serie,op,dados_torque,torque_realizado_em,dados_autocontrole,autocontrole_realizado_em", "id":f"eq.{ident}", "limit":"2"})
                if len(rows)!=1 or _normaliza_codigo(rows[0].get("numero_serie"))!=serie or normalizar_op_totvs(rows[0].get("op"))!=op:
                    raise ValueError("Registro divergente")
                row=rows[0]
                realizado = bool(row.get("autocontrole_realizado_em"))
                erro_rpc = False
                try:
                    info = supabase_post("rpc/consultar_autocontrole_montagem_mola", {"p_numero_serie":serie,"p_op":op})
                    if not isinstance(info,dict) or not isinstance(info.get("realizado"),bool):
                        raise ValueError("Resposta inválida")
                    realizado = realizado or info["realizado"]
                except Exception:
                    erro_rpc = True
                torque = row.get("dados_torque")
                pontos = torque.get("pontos",{}) if isinstance(torque,dict) else {}
                if not isinstance(pontos,dict): pontos={}
                estado = "REALIZADO" if realizado else ("NÃO VERIFICADO" if erro_rpc else "PENDENTE")
                texto = "AUTOCONTROLE: "+estado+"\nTORQUE: "+("REGISTRADO" if pontos or row.get("torque_realizado_em") else "NÃO REGISTRADO")+" | "+str(len(pontos))+" pontos"
                detalhes = ["OP: "+op+" | Série: "+serie, texto, "A confirmação da montagem não substitui a inspeção do QG."]
                if row.get("autocontrole_realizado_em"): detalhes.append("Autocontrole em: "+_fmt_data_local(row["autocontrole_realizado_em"]))
                if row.get("torque_realizado_em"): detalhes.append("Torque em: "+_fmt_data_local(row["torque_realizado_em"]))
                for nome,p in sorted(pontos.items()):
                    if isinstance(p,dict):
                        detalhes.append(str(nome)+" | Torque: "+str(p.get("torque","-"))+" | Pset: "+str(p.get("pset","-"))+" | Ângulo: "+str(p.get("angulo","-"))+" | Status: "+str(p.get("status","-")))
                cor = SUCCESS if realizado else WARNING
            except Exception:
                texto="AUTOCONTROLE / TORQUE: consulta indisponível"
                detalhes=[texto]
                cor=WARNING
            def mostrar(dt):
                atual=App.get_running_app().item_atual or {}
                if self.manager.current_screen is not self or atual.get("id")!=ident or _normaliza_codigo(atual.get("numero_serie"))!=serie or normalizar_op_totvs(atual.get("op"))!=op:
                    return
                self.lbl_montagem.text=texto
                self.lbl_montagem.color=cor
                self._montagem_detalhes="\n\n".join(detalhes)
            Clock.schedule_once(mostrar,0)
        threading.Thread(target=worker,daemon=True).start()

    def _parar_alerta_produto(self):
        if self._piscar_evento is not None:
            self._piscar_evento.cancel()
            self._piscar_evento = None
        self.lbl_invertido.text = ""
        self.lbl_invertido.opacity = 0
        self.lbl_invertido.height = 0

    def _piscar_produto(self, dt):
        self.lbl_invertido.opacity = 0.35 if self.lbl_invertido.opacity > 0.5 else 1

    def _popup_referencia(self, titulo, texto, usar=None):
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        sc = ScrollView(do_scroll_x=False)
        lbl = Label(text=texto, color=TEXT_LIGHT, halign="left", valign="top", size_hint_y=None)
        lbl.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        lbl.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(50), v[1] + dp(12))))
        sc.add_widget(lbl)
        box.add_widget(sc)
        popup = Popup(title=titulo, content=box, size_hint=(0.92, 0.76))
        if usar:
            btn = StyledButton("Usar referência no complemento", size_hint_y=None, height=dp(48))
            btn.bind(on_release=lambda *_: (usar(), popup.dismiss()))
            box.add_widget(btn)
        fechar = StyledButton("Fechar", primary=False, size_hint_y=None, height=dp(44))
        fechar.bind(on_release=lambda *_: popup.dismiss())
        box.add_widget(fechar)
        popup.open()

    def _consultar_produto(self, op):
        self._consulta_geracao += 1
        geracao = self._consulta_geracao
        self._parar_alerta_produto()
        self._descricao_produto_completa = ""
        self._codigo_desenho = ""
        self.btn_desenho.disabled = True
        self.lbl_produto.text = "Produto: aguardando integração..."
        self.lbl_descricao.text = "Condição INVERTIDO ainda não verificada."
        item = dict(App.get_running_app().item_atual or {})
        tipo = _normaliza_codigo(item.get("tipo_producao")).upper()
        if not is_mola(tipo):
            return
        tabela = "apontamentos_mola"
        apontamento_id = item.get("id")
        serie = _normaliza_codigo(item.get("numero_serie"))

        def worker():
            dados, erro = None, None
            try:
                if apontamento_id is None or not tabela or not op or not serie:
                    raise ValueError("Identificação do apontamento incompleta.")
                rows = supabase_get(tabela, {"select": "id,numero_serie,op,dados_integracao", "id": f"eq.{apontamento_id}", "limit": "2"})
                if len(rows) != 1 or normalizar_op_totvs(rows[0].get("op")).upper() != op.upper() or _normaliza_codigo(rows[0].get("numero_serie")) != serie:
                    raise ValueError("Apontamento alterado ou não localizado.")
                dados = rows[0].get("dados_integracao")
                if not isinstance(dados, dict) or dados.get("status") not in ("sincronizado", "parcial"):
                    erro = "Aguardando sincronização da estrutura." if tipo == "MOLA" else "Aguardando sincronização do produto."
                elif str(dados.get("op", "")).strip().upper() != op.upper() or not str(dados.get("codigo_produto") or "").strip() or not str(dados.get("descricao") or "").strip():
                    erro = "Dados de integração incompletos."
            except Exception:
                erro = "Consulta da integração no Supabase indisponível."
            Clock.schedule_once(lambda dt: self._exibir_produto(geracao, dados, erro, op), 0)

        threading.Thread(target=worker, daemon=True).start()

    def _exibir_produto(self, geracao, dados, erro, op):
        if geracao != self._consulta_geracao:
            return
        if erro:
            self.lbl_produto.text = "Produto: NÃO IDENTIFICADO"
            self.lbl_descricao.text = erro + " INVERTIDO não verificado."
            self._retry_produto = Clock.schedule_once(lambda dt: self._consultar_produto(op) if geracao == self._consulta_geracao else None, 5)
            return
        codigo = str(dados["codigo_produto"]).strip()
        self.lbl_produto.text = "Produto: " + codigo
        self._codigo_desenho = codigo
        self.btn_desenho.disabled = False
        self._descricao_produto_completa = str(dados["descricao"]).strip()
        self.lbl_descricao.text = self._descricao_produto_completa
        if produto_invertido(codigo):
            self.lbl_invertido.text = "INVERTIDO"
            self.lbl_invertido.height = dp(46)
            self.lbl_invertido.opacity = 1
            self._piscar_evento = Clock.schedule_interval(self._piscar_produto, 0.65)
        item = App.get_running_app().item_atual or {}
        if is_mola(item.get("tipo_producao")):
            if dados.get("estrutura_status") != "sincronizado":
                for idx in (4, 5, 12):
                    card = self.question_cards.get(idx)
                    if card and hasattr(card, "referencia_lbl"):
                        card.referencia_lbl.text = "Estrutura: aguardando sincronização"
                        card.buttons["✅"].disabled = True
                self._retry_produto = Clock.schedule_once(lambda dt: self._consultar_produto(op) if geracao == self._consulta_geracao else None, 15)
                return
            componentes = dados.get("componentes") or {}
            for idx, prefixo in ((4, "GRP"), (5, "FMO"), (12, "KCC")):
                self._mostrar_componente(idx, prefixo, componentes.get(prefixo) or [])

    def _abrir_desenho(self):
        if self._popup_desenho is not None or not self._codigo_desenho:
            return
        if platform != "android":
            self._popup_referencia("Desenho", "Visualização de PDF disponível no Android.")
            return
        from urllib.parse import quote
        import tempfile
        import shutil
        from kivy.uix.image import Image as KivyImage
        from kivy.core.image import Image as CoreImage
        from io import BytesIO

        app = App.get_running_app()
        codigo = re.sub(r"[-.]", ".", self._codigo_desenho.strip().upper())
        if not re.fullmatch(r"[A-Z0-9]+(?:\.[A-Z0-9]+)*", codigo) or codigo[:3] not in {"CBI","CEN","CES","CIB","CJV","CLI","CMD","CMT","CRS","CTK","CUS","CVD"}:
            self._popup_referencia("Desenho", "Código fora das famílias disponíveis.")
            return
        box = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
        msg = Label(text="Consultando biblioteca técnica", size_hint_y=None, height=dp(55), halign="center", valign="middle")
        msg.bind(size=lambda w, v: setattr(w, "text_size", v))
        box.add_widget(msg)
        area = BoxLayout(orientation="vertical", spacing=dp(8))
        box.add_widget(area)
        fechar = StyledButton("Voltar ao checklist", primary=False, size_hint_y=None, height=dp(48))
        box.add_widget(fechar)
        popup = Popup(title="Desenho - " + codigo, content=box, size_hint=(0.98, 0.98), auto_dismiss=False)
        self._popup_desenho = popup
        state = {"closed": False, "busy": False, "page": 0, "count": 0, "dir": None, "revision": ""}
        def fechar_popup(*_):
            popup.dismiss()
        fechar.bind(on_release=fechar_popup)
        def limpar():
            if state["dir"]:
                shutil.rmtree(state["dir"], ignore_errors=True)
                state["dir"] = None
        def saiu(*_):
            state["closed"] = True
            self._popup_desenho = None
            if not state["busy"]:
                limpar()
        popup.bind(on_dismiss=saiu)

        def autenticar_biblioteca():
            if state["closed"] or state["busy"]:
                return
            usuario = str(getattr(app, "totvs_user", "") or "").strip().lower()
            senha = str(getattr(app, "totvs_pass", "") or "")
            area.clear_widgets()
            if not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", usuario) or not senha:
                msg.text = "Sessão inválida. Entre novamente na tela inicial."
                return
            email = usuario + "@iberoequipamentos.com.br"
            msg.text = "Verificando autorização da biblioteca..."
            state["busy"] = True
            def worker():
                token = None
                aviso = "Não foi possível conectar à biblioteca."
                try:
                    with requests.post(SUPABASE_URL + "/auth/v1/token",
                                       params={"grant_type": "password"},
                                       headers={"apikey": SUPABASE_KEY},
                                       json={"email": email, "password": senha},
                                       timeout=20, allow_redirects=False) as resp:
                        if resp.status_code == 200:
                            token = resp.json().get("access_token")
                        elif resp.status_code in (400, 401, 403):
                            aviso = "Acesso à biblioteca não autorizado. Verifique o cadastro e a senha com o responsável."
                except Exception:
                    pass
                def terminou(dt):
                    state["busy"] = False
                    if state["closed"]:
                        limpar()
                        return
                    if str(getattr(app, "totvs_user", "") or "").strip().lower() != usuario or not getattr(app, "totvs_pass", ""):
                        popup.dismiss()
                        return
                    if not token:
                        msg.text = aviso
                        return
                    app._biblioteca_token = token
                    app._biblioteca_usuario = usuario
                    baixar(token)
                Clock.schedule_once(terminou, 0)
            threading.Thread(target=worker, daemon=True).start()

        def baixar(token):
            if state["closed"] or state["busy"]:
                return
            state["busy"] = True
            area.clear_widgets()
            msg.text = "Consultando revisão no Supabase..."
            area.add_widget(Label(text="Carregando desenho...", color=TEXT_LIGHT))
            def worker():
                erro = None
                try:
                    headers = {"apikey": SUPABASE_KEY, "Authorization": "Bearer " + token}
                    with requests.get(SUPABASE_URL + "/rest/v1/desenhos_tecnicos", params={"select":"codigo_produto,caminho_storage,revisao,hash_sha256,tamanho_bytes","codigo_produto":"eq."+codigo,"limit":2}, headers=headers, timeout=20, allow_redirects=False) as resp:
                        if resp.status_code in (401,403):
                            raise PermissionError()
                        resp.raise_for_status()
                        rows = resp.json()
                    if len(rows) != 1:
                        raise ValueError("Desenho não encontrado na biblioteca autorizada.")
                    row = rows[0]
                    caminho = codigo[:3] + "/" + codigo + ".pdf"
                    if row.get("caminho_storage") != caminho:
                        raise ValueError("Caminho do desenho inconsistente.")
                    tamanho = int(row["tamanho_bytes"])
                    if tamanho <= 0 or tamanho > 50*1024*1024:
                        raise ValueError("Tamanho do PDF fora do limite.")
                    state["dir"] = tempfile.mkdtemp(prefix="desenho_", dir=app.user_data_dir)
                    arquivo = Path(state["dir"]) / "desenho.pdf"
                    sha = hashlib.sha256()
                    total = 0
                    with requests.get(SUPABASE_URL + "/storage/v1/object/authenticated/desenhos-tecnicos/" + quote(caminho, safe="/"), headers=headers, timeout=(10,90), stream=True, allow_redirects=False) as resp:
                        if resp.status_code in (401,403):
                            raise PermissionError()
                        resp.raise_for_status()
                        with arquivo.open("wb") as f:
                            for chunk in resp.iter_content(65536):
                                if state["closed"]:
                                    raise RuntimeError()
                                total += len(chunk)
                                if total > tamanho:
                                    raise ValueError("PDF alterado durante a sincronização. Tente novamente.")
                                sha.update(chunk)
                                f.write(chunk)
                    if total != tamanho or sha.hexdigest() != row["hash_sha256"]:
                        raise ValueError("PDF ainda não corresponde à revisão do índice. Tente novamente.")
                    with arquivo.open("rb") as f:
                        if f.read(5) != b"%PDF-":
                            raise ValueError("Arquivo inválido.")
                    state["revision"] = "Sem revisão no nome" if row["revisao"] is None else "REV " + str(row["revisao"]).zfill(2)
                except PermissionError:
                    erro = "auth"
                except ValueError as exc:
                    erro = str(exc)
                except Exception:
                    erro = "Falha ao consultar ou baixar o PDF."
                def terminou(dt):
                    state["busy"] = False
                    if state["closed"]:
                        limpar()
                        return
                    if erro:
                        limpar()
                        if erro == "auth":
                            app._biblioteca_token = ""
                            if not state.get("reauth"):
                                state["reauth"] = True
                                autenticar_biblioteca()
                            else:
                                area.clear_widgets()
                                msg.text = "Acesso ao desenho não autorizado."
                        else:
                            area.clear_widgets()
                            msg.text = erro
                        return
                    montar_visualizador()
                Clock.schedule_once(terminou, 0)
            threading.Thread(target=worker, daemon=True).start()

        def montar_visualizador():
            area.clear_widgets()
            nav = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(5))
            anterior = StyledButton("Anterior")
            proxima = StyledButton("Próxima")
            menos = StyledButton("-")
            mais = StyledButton("+")
            for b in (anterior, proxima, menos, mais):
                nav.add_widget(b)
            area.add_widget(nav)
            sc = ScrollView(do_scroll_x=True, do_scroll_y=True)
            imagem = KivyImage(size_hint=(None,None), allow_stretch=True, keep_ratio=True)
            sc.add_widget(imagem)
            area.add_widget(sc)
            zoom = [1.0]
            def ajustar(*_):
                if imagem.texture:
                    w = max(dp(100), sc.width) * zoom[0]
                    imagem.size = (w, w * imagem.texture.height / imagem.texture.width)
            sc.bind(size=ajustar)
            def ampliar(delta):
                zoom[0] = max(1.0, min(4.0, zoom[0] + delta))
                ajustar()
            menos.bind(on_release=lambda *_: ampliar(-0.5))
            mais.bind(on_release=lambda *_: ampliar(0.5))
            def render(pagina):
                if state["closed"] or state["busy"] or pagina < 0 or (state["count"] and pagina >= state["count"]):
                    return
                state["busy"] = True
                anterior.disabled = proxima.disabled = True
                msg.text = "Renderizando página..."
                def worker():
                    raw = None
                    count = 0
                    erro_render = ""
                    etapa = "Inicialização Android"
                    descriptor = renderer = page = bitmap = output = None
                    try:
                        from jnius import autoclass
                        File = autoclass("java.io.File")
                        PFD = autoclass("android.os.ParcelFileDescriptor")
                        Renderer = autoclass("android.graphics.pdf.PdfRenderer")
                        Bitmap = autoclass("android.graphics.Bitmap")
                        Config = autoclass("android.graphics.Bitmap$Config")
                        Format = autoclass("android.graphics.Bitmap$CompressFormat")
                        Stream = autoclass("java.io.FileOutputStream")
                        arquivo = str(Path(state["dir"]) / "desenho.pdf")
                        png = str(Path(state["dir"]) / "pagina.png")
                        etapa = "Abrir arquivo PDF"
                        descriptor = PFD.open(File(arquivo), PFD.MODE_READ_ONLY)
                        etapa = "Inicializar PdfRenderer"
                        renderer = Renderer(descriptor)
                        count = renderer.getPageCount()
                        etapa = "Abrir página"
                        page = renderer.openPage(pagina)
                        etapa = "Criar bitmap"
                        escala = min(1800.0 / max(page.getWidth(), page.getHeight()), 4.0)
                        bitmap = Bitmap.createBitmap(max(1,int(page.getWidth()*escala)), max(1,int(page.getHeight()*escala)), Config.ARGB_8888)
                        # Avoid eraseColor(int/long) overload ambiguity in PyJNIus.
                        # Composite transparent pixels onto white after rendering.
                        etapa = "Renderizar página"
                        Matrix = autoclass("android.graphics.Matrix")
                        Rect = autoclass("android.graphics.Rect")
                        matriz = Matrix()
                        matriz.setScale(float(bitmap.getWidth()) / page.getWidth(), float(bitmap.getHeight()) / page.getHeight())
                        destino = Rect(0, 0, bitmap.getWidth(), bitmap.getHeight())
                        page.render(bitmap, destino, matriz, 1)
                        etapa = "Converter imagem PNG"
                        output = Stream(png)
                        if not bitmap.compress(Format.PNG, 100, output):
                            raise RuntimeError()
                        output.close()
                        output = None
                        etapa = "Compor fundo branco"
                        from PIL import Image as PILImage
                        with PILImage.open(png) as rendered:
                            rgba = rendered.convert("RGBA")
                            fundo = PILImage.new("RGB", rgba.size, "white")
                            fundo.paste(rgba, mask=rgba.getchannel("A"))
                            with BytesIO() as buffer:
                                fundo.save(buffer, format="PNG")
                                raw = buffer.getvalue()
                    except Exception as exc:
                        raw = None
                        erro_render = etapa + ": " + str(exc)
                        from kivy.logger import Logger
                        Logger.exception("Desenho: falha na renderização")
                    finally:
                        for obj in (output,page,renderer):
                            if obj is not None:
                                try: obj.close()
                                except Exception: pass
                        if renderer is None and descriptor is not None:
                            try: descriptor.close()
                            except Exception: pass
                        if bitmap is not None:
                            try: bitmap.recycle()
                            except Exception: pass
                    def terminou(dt):
                        state["busy"] = False
                        if state["closed"]:
                            limpar()
                            return
                        if raw is None:
                            msg.text = "Falha ao renderizar PDF. " + erro_render[:220]
                            msg.height = dp(110)
                            anterior.disabled = state["page"] <= 0
                            proxima.disabled = not state["count"] or state["page"] >= state["count"]-1
                            return
                        try:
                            imagem.texture = CoreImage(BytesIO(raw), ext="png").texture
                            state["page"], state["count"] = pagina, count
                            msg.height = dp(55)
                            msg.text = state["revision"] + " | Página " + str(pagina+1) + "/" + str(count)
                            ajustar()
                            sc.scroll_y = 1
                            sc.scroll_x = 0
                        except Exception:
                            msg.text = "Falha ao exibir a página."
                        anterior.disabled = state["page"] <= 0
                        proxima.disabled = state["page"] >= state["count"]-1
                    Clock.schedule_once(terminou, 0)
                threading.Thread(target=worker, daemon=True).start()
            anterior.bind(on_release=lambda *_: render(state["page"]-1))
            proxima.bind(on_release=lambda *_: render(state["page"]+1))
            render(0)

        popup.open()
        token = getattr(app, "_biblioteca_token", "")
        usuario = str(getattr(app, "totvs_user", "") or "").strip().lower()
        if token and getattr(app, "_biblioteca_usuario", "") == usuario and getattr(app, "totvs_pass", ""):
            baixar(token)
        else:
            autenticar_biblioteca()

    def _mostrar_componente(self, idx, prefixo, componentes):
        card = self.question_cards.get(idx)
        if not card or not hasattr(card, "referencia_lbl"):
            return
        validos = [c for c in componentes if isinstance(c, dict) and str(c.get("codigo") or "").strip() and str(c.get("descricao") or "").strip()]
        if not validos or len(validos) != len(componentes):
            card.referencia_lbl.text = "Estrutura: " + prefixo + " não localizado ou cadastro incompleto. Não é possível marcar CONFORME."
            card.referencia_disponivel = False
            card.buttons["✅"].disabled = True
            return
        texto = "\n\n".join(str(c["codigo"]).strip() + "\n" + str(c["descricao"]).strip() for c in validos)
        card.referencia_completa = texto
        card.referencia_lbl.text = "Previsto na estrutura:\n" + texto
        card.referencia_disponivel = True
        card.buttons["✅"].disabled = False

    def set_status(self, texto):
        self.status.text = texto

    def voltar(self):
        if not self.busy:
            app = App.get_running_app()
            self.manager.current = getattr(app, "tela_origem_pendentes", "pendentes_hoje") or "pendentes_hoje"

    def montar_checklist(self):
        app = App.get_running_app()
        item = app.item_atual or {}
        numero_serie = _normaliza_codigo(item.get("numero_serie"))
        op = normalizar_op_totvs(item.get("op"))
        tipo = _normaliza_codigo(item.get("tipo_producao")).upper()
        self.lbl_info.text = f"Série: {numero_serie} | OP: {op or '-'} | Tipo: {tipo or '-'}"
        self.content.clear_widgets()
        if is_mola(tipo):
            self.content.add_widget(self.produto_card)
        self.question_cards = {}
        self.respostas = {}
        self.rastreio_esq_input = None
        self.rastreio_dir_input = None

        if is_eixo(tipo):
            rastreio_card = Card(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None, height=dp(130), bg=CARD_BG, border=CARD_BORDER)
            rastreio_card.add_widget(Label(
                text="Rastreio Cubo (E / D)",
                color=TEXT_DARK,
                bold=True,
                halign="left",
                valign="middle",
                size_hint_y=None,
                height=dp(28),
            ))
            rastreio_row = BoxLayout(orientation="horizontal", spacing=dp(10), size_hint_y=None, height=dp(48))
            self.rastreio_esq_input = StyledInput("E", input_type="text", keyboard_suggestions=False, size_hint_y=None, height=dp(46), navy=False)
            self.rastreio_esq_input.max_text_length = 4
            self.rastreio_dir_input = StyledInput("D", input_type="text", keyboard_suggestions=False, size_hint_y=None, height=dp(46), navy=False)
            self.rastreio_dir_input.max_text_length = 4
            rastreio_row.add_widget(self.rastreio_esq_input)
            rastreio_row.add_widget(self.rastreio_dir_input)
            rastreio_card.add_widget(rastreio_row)
            rastreio_card.add_widget(Label(
                text="Digite o rastreio do cubo esquerdo e direito. Ex.: E:290 / D:450",
                color=TEXT_MUTED,
                font_size="12sp",
                halign="left",
                valign="middle",
                size_hint_y=None,
                height=dp(24),
            ))
            self.content.add_widget(rastreio_card)

        perguntas = perguntas_por_tipo(tipo)
        for idx, pergunta in enumerate(perguntas, start=1):
            qcard = QuestionCard(idx, pergunta, on_change=self._on_resposta_change, tipo_producao=tipo)
            self.question_cards[idx] = qcard
            self.content.add_widget(qcard)

        self.foto_local_path = ""
        foto_card = Card(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None, height=dp(134), bg=CARD_BG, border=CARD_BORDER)
        foto_card.add_widget(Label(text="Foto do checklist - vista superior do produto", color=TEXT_DARK, bold=True, halign="left", valign="middle", size_hint_y=None, height=dp(28)))
        foto_row = BoxLayout(orientation="horizontal", spacing=dp(10), size_hint_y=None, height=dp(52))
        btn_foto = StyledButton("Abrir câmera do tablet", primary=True, size_hint_x=0.42)
        btn_foto.bind(on_release=lambda *_: self.abrir_camera())
        self.lbl_foto = Label(text="Nenhuma foto anexada ainda. A foto será feita pela câmera nativa do tablet e anexada ao PDF.", color=TEXT_MUTED, halign="left", valign="middle", size_hint_x=0.58)
        self.lbl_foto.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        foto_row.add_widget(btn_foto)
        foto_row.add_widget(self.lbl_foto)
        foto_card.add_widget(foto_row)
        foto_card.add_widget(Label(text=f"Pasta padrão: {pasta_base_documentos()} / TIPO / NÚMERO_SÉRIE", color=TEXT_MUTED, font_size="12sp", halign="left", valign="middle", size_hint_y=None, height=dp(24)))
        self.content.add_widget(foto_card)

        botoes = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(10))
        self.btn_salvar = StyledButton("💾 Salvar Checklist", primary=True)
        self.btn_salvar.bind(on_release=lambda *_: self.salvar())
        btn_cancelar = StyledButton("Cancelar", primary=False)
        btn_cancelar.bind(on_release=lambda *_: self.voltar())
        botoes.add_widget(self.btn_salvar)
        botoes.add_widget(btn_cancelar)
        self.content.add_widget(botoes)
        self.set_status("CONFORME = OK-REVISADO | NÃO CONF. = RETRABALHO | N/A = não aplicável")

    def _on_resposta_change(self, idx, emoji):
        self.respostas[idx] = emoji

    def abrir_camera(self):
        """
        Abre a câmera nativa do tablet — mesma lógica da versão que funcionava
        neste tablet (Plyer primeiro, Intent + Uri.fromFile como alternativa).
        """
        garantir_permissao_camera_android()

        app = App.get_running_app()
        item = app.item_atual or {}

        try:
            pasta = pasta_fotos_local(item)
            arquivo = pasta / nome_foto_local(item)
            self._foto_pendente_path = str(arquivo)
            # Cópia privada que o gerador de PDF sempre consegue ler.
            self._foto_pdf_path = str(pasta_fotos_privada_app(item) / arquivo.name)
        except Exception as e:
            self.set_status(f"Erro ao preparar pasta da foto: {e}")
            return

        if native_camera is not None:
            try:
                native_camera.take_picture(
                    filename=self._foto_pendente_path,
                    on_complete=self._foto_nativa_concluida,
                )
                self.set_status("Câmera nativa aberta. Tire a foto e confirme.")
                return
            except Exception as e:
                self.set_status(f"Câmera nativa via Plyer falhou. Tentando alternativa. Detalhe: {e}")

        if platform == "android":
            try:
                if self._abrir_camera_nativa_android(self._foto_pendente_path):
                    return
            except Exception as e:
                self.set_status(f"Câmera nativa Android falhou. Abrindo câmera interna. Detalhe: {e}")

        self._abrir_camera_kivy_popup(item)

    def _foto_nativa_concluida(self, filename=None, *args):
        # Callback pode vir fora da thread principal.
        Clock.schedule_once(lambda dt: self._finalizar_foto_nativa(filename), 0)

    def _finalizar_foto_nativa(self, filename=None):
        """Anexa a foto tirada pela câmera nativa ao checklist."""
        caminho = _normaliza_codigo(filename) or self._foto_pendente_path
        if caminho.startswith("content://"):
            caminho = self._foto_pendente_path

        arquivo = Path(caminho)
        if not arquivo.exists() or arquivo.stat().st_size <= 0:
            self.set_status("Foto não foi salva. Abra a câmera novamente e confirme a captura.")
            return

        try:
            self._normalizar_foto_pos_camera(arquivo)
        except Exception:
            pass

        # Garante uma cópia legível na pasta privada do app, que o gerador de
        # PDF sempre consegue abrir mesmo quando a pasta pública fica bloqueada.
        anexado = arquivo
        destino_pdf = Path(getattr(self, "_foto_pdf_path", "") or caminho)
        if str(destino_pdf) != str(arquivo):
            try:
                destino_pdf.parent.mkdir(parents=True, exist_ok=True)
                destino_pdf.write_bytes(arquivo.read_bytes())
                anexado = destino_pdf
            except Exception:
                anexado = arquivo

        self.foto_local_path = str(anexado)
        if self.lbl_foto:
            self.lbl_foto.text = f"Foto salva localmente\n{anexado}"
        self.set_status(f"Foto salva com câmera nativa: {anexado.name}")

    def _normalizar_foto_pos_camera(self, arquivo):
        """Aplica orientação EXIF da câmera nativa sem reduzir qualidade perceptível."""
        try:
            from PIL import Image, ImageOps
            img = Image.open(str(arquivo))
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(str(arquivo), quality=95)
        except Exception:
            raise

    def _abrir_camera_nativa_android(self, arquivo_path):
        """
        Abre a câmera nativa do Android via Intent + Uri.fromFile, igual à
        versão que funcionava neste tablet. StrictMode.disableDeathOnFileUriExposure
        evita a FileUriExposedException ao passar uma URI file:// para o app da câmera.
        """
        try:
            from jnius import autoclass
            from android import activity

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            MediaStore = autoclass("android.provider.MediaStore")
            Uri = autoclass("android.net.Uri")
            File = autoclass("java.io.File")

            try:
                StrictMode = autoclass("android.os.StrictMode")
                StrictMode.disableDeathOnFileUriExposure()
            except Exception:
                pass

            arquivo = File(arquivo_path)
            parent = arquivo.getParentFile()
            if parent is not None and not parent.exists():
                parent.mkdirs()

            uri = Uri.fromFile(arquivo)
            intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
            intent.putExtra(MediaStore.EXTRA_OUTPUT, uri)

            self._camera_request_code = 7813
            try:
                activity.unbind(on_activity_result=self._on_camera_activity_result)
            except Exception:
                pass
            activity.bind(on_activity_result=self._on_camera_activity_result)

            PythonActivity.mActivity.startActivityForResult(intent, self._camera_request_code)
            self.set_status("Câmera nativa aberta. Tire a foto e confirme.")
            return True
        except Exception:
            try:
                from android import activity
                activity.unbind(on_activity_result=self._on_camera_activity_result)
            except Exception:
                pass
            return False

    def _on_camera_activity_result(self, request_code, result_code, intent):
        try:
            if int(request_code) != int(getattr(self, "_camera_request_code", -1)):
                return
        except Exception:
            return

        try:
            from android import activity
            activity.unbind(on_activity_result=self._on_camera_activity_result)
        except Exception:
            pass

        Clock.schedule_once(lambda dt: self._finalizar_foto_nativa(self._foto_pendente_path), 0)

    def _abrir_camera_kivy_popup(self, item):
        """
        Fallback seguro usando câmera interna do Kivy.
        Agora o preview abre já rotacionado dentro de um container, sem precisar clicar em Girar.

        Ajustes possíveis via teste.env, se algum tablet inverter:
        CAMERA_PREVIEW_ROTATION=270   # 0, 90, 180 ou 270
        FOTO_ROTATION=270             # rotação aplicada no arquivo salvo
        FOTO_FLIP_HORIZONTAL=0
        FOTO_FLIP_VERTICAL=0
        """
        if Camera is None:
            self.set_status("Erro: câmera não disponível neste ambiente. No APK Android, confira a permissão CAMERA no buildozer.spec.")
            return

        try:
            preview_rotation = int(os.getenv("CAMERA_PREVIEW_ROTATION", "270"))
        except Exception:
            preview_rotation = 270

        try:
            foto_rotation = int(os.getenv("FOTO_ROTATION", str(preview_rotation)))
        except Exception:
            foto_rotation = preview_rotation

        layout = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))

        preview_area = FloatLayout(size_hint_y=1)
        camera = Camera(index=CAMERA_TRASEIRA_INDEX, play=True, resolution=(1920, 1080))
        camera.allow_stretch = True
        camera.keep_ratio = True

        # Rotaciona o WIDGET da câmera, não apenas a imagem salva.
        # Isso corrige o preview que estava abrindo deitado no tablet.
        scatter = Scatter(
            do_rotation=False,
            do_translation=False,
            do_scale=False,
            auto_bring_to_front=False,
        )
        scatter.rotation = preview_rotation
        scatter.add_widget(camera)
        preview_area.add_widget(scatter)

        def ajustar_preview(*_):
            w, h = preview_area.size
            if w <= 0 or h <= 0:
                return

            rot = abs(preview_rotation) % 180
            if rot == 90:
                # Quando gira 90/270, troca largura/altura para ocupar o espaço corretamente.
                cam_w, cam_h = h, w
            else:
                cam_w, cam_h = w, h

            camera.size_hint = (None, None)
            camera.pos = (0, 0)
            camera.size = (cam_w, cam_h)

            scatter.size_hint = (None, None)
            scatter.size = (cam_w, cam_h)
            scatter.center = preview_area.center

        preview_area.bind(size=ajustar_preview, pos=ajustar_preview)
        Clock.schedule_once(lambda dt: ajustar_preview(), 0.1)
        Clock.schedule_once(lambda dt: ajustar_preview(), 0.6)

        layout.add_widget(preview_area)

        botoes = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        btn_capturar = StyledButton("Salvar foto", primary=True)
        btn_fechar = StyledButton("Fechar", primary=False)
        botoes.add_widget(btn_capturar)
        botoes.add_widget(btn_fechar)
        layout.add_widget(botoes)

        popup = Popup(title="Foto - vista superior", content=layout, size_hint=(0.94, 0.94))

        def capturar(*_):
            try:
                texture = camera.texture
                if texture is None:
                    raise RuntimeError("Câmera ainda não carregou a imagem. Aguarde 1 segundo e tente novamente.")

                size = texture.size
                pixels = texture.pixels

                from PIL import Image
                img = Image.frombytes("RGBA", size, pixels)

                if foto_rotation:
                    img = img.rotate(foto_rotation, expand=True)
                if os.getenv("FOTO_FLIP_VERTICAL", "0") == "1":
                    img = img.transpose(Image.FLIP_TOP_BOTTOM)
                if os.getenv("FOTO_FLIP_HORIZONTAL", "0") == "1":
                    img = img.transpose(Image.FLIP_LEFT_RIGHT)
                if img.mode != "RGB":
                    img = img.convert("RGB")

                arquivo = salvar_foto_para_pdf(img, item)

                camera.play = False
                self.foto_local_path = str(arquivo)
                if self.lbl_foto:
                    self.lbl_foto.text = f"Foto anexada ao PDF\n{arquivo}"
                self.set_status(f"Foto salva pela camera do app: {arquivo.name}")
                popup.dismiss()
            except Exception as e:
                self.set_status(f"Erro ao salvar foto local: {e}")

        def fechar(*_):
            try:
                camera.play = False
            except Exception:
                pass
            popup.dismiss()

        btn_capturar.bind(on_release=capturar)
        btn_fechar.bind(on_release=fechar)
        popup.bind(on_dismiss=lambda *_: setattr(camera, "play", False))
        popup.open()

    def salvar(self):
        if self.busy:
            return
        app = App.get_running_app()
        item = app.item_atual or {}
        tipo = _normaliza_codigo(item.get("tipo_producao")).upper()
        perguntas = perguntas_por_tipo(tipo)
        faltantes = [idx for idx in range(1, len(perguntas) + 1) if not self.respostas.get(idx)]
        if faltantes:
            self.set_status(f"⚠️ Responda todos os itens. Falta(m): {', '.join(str(x) for x in faltantes)}")
            return
        complementos = {idx: qcard.get_complemento() for idx, qcard in self.question_cards.items()}
        if is_eixo(tipo):
            complementos["RASTREIO_ESQ"] = normalizar_texto(self.rastreio_esq_input.text if self.rastreio_esq_input else "")
            complementos["RASTREIO_DIR"] = normalizar_texto(self.rastreio_dir_input.text if self.rastreio_dir_input else "")
        if tipo == "MANGA":
            medida_entre_centro = normalizar_texto(complementos.get(ITEM_MANGA_ENTRE_CENTRO_BRACOS_IDX, ""))
            if not validar_medicao_numerica(medida_entre_centro):
                self.set_status("⚠️ Informe numericamente a cota do entre centro dos braços do MANGA.")
                return
            medida_bsap = normalizar_texto(complementos.get(ITEM_MANGA_BSAP_IDX, ""))
            if not validar_medicao_numerica(medida_bsap):
                self.set_status("⚠️ Informe numericamente a medida do BSAP encontrada.")
                return
        if tipo == "MOLA":
            sem_referencia = [idx for idx in (4, 5, 12) if self.respostas.get(idx) == "✅" and not self.question_cards[idx].referencia_disponivel]
            if sem_referencia:
                self.set_status("⚠️ Aguarde a referência da estrutura antes de marcar CONFORME.")
                return
            faltam_obs = [idx for idx in ITENS_OBS_OBRIGATORIA_MOLA if idx not in (4, 5, 12) and not normalizar_texto(complementos.get(idx, ""))]
            if faltam_obs:
                keys = item_keys_por_tipo(tipo)
                nomes = ", ".join(keys.get(i, str(i)) for i in faltam_obs)
                self.set_status(f"⚠️ Preencha as observações obrigatórias da MOLA: {nomes}")
                return
        if is_eixo(tipo):
            faltam_modelo = [idx for idx in ITENS_OBS_OBRIGATORIA_EIXO if not normalizar_texto(complementos.get(idx, ""))]
            if faltam_modelo:
                keys = item_keys_por_tipo(tipo)
                nomes = ", ".join(keys.get(i, str(i)) for i in faltam_modelo)
                self.set_status(f"⚠️ Preencha os modelos obrigatórios do EIXO: {nomes}")
                return
        self.busy = True
        self.btn_salvar.disabled = True
        self.set_status("Salvando checklist, gerando PDF e sincronizando no Supabase...")
        foto_path = self.foto_local_path
        threading.Thread(target=self._worker_salvar, args=(item, dict(self.respostas), complementos, app.usuario, foto_path), daemon=True).start()

    def _worker_salvar(self, item, respostas, complementos, usuario, foto_path):
        try:
            pdf_path = gerar_pdf_checklist_local(item, respostas, complementos, usuario, foto_path)
            resultado_fluxo = processar_fluxo_pos_checklist(item, respostas, complementos, usuario)
            Clock.schedule_once(lambda dt: self._salvo_ok(foto_path, pdf_path, resultado_fluxo), 0)
        except Exception as e:
            erro_msg = str(e)
            Clock.schedule_once(lambda dt, erro_msg=erro_msg: self._salvo_erro(erro_msg), 0)

    def _salvo_ok(self, foto_path="", pdf_path="", resultado_fluxo=""):
        self.busy = False
        self.btn_salvar.disabled = False
        if foto_path:
            msg_foto = f"Foto local: {foto_path}"
        else:
            msg_foto = "Foto local: nenhuma foto anexada."
        if pdf_path:
            msg_pdf = f"PDF local: {pdf_path}"
        else:
            msg_pdf = "PDF local: não gerado."
        extra = f"\n\n{resultado_fluxo}" if resultado_fluxo else ""
        self.set_status(f"Checklist salvo com sucesso.\n{msg_foto}\n{msg_pdf}{extra}")
        Clock.schedule_once(lambda dt: self._voltar_e_atualizar(), 1.4)

    def _salvo_erro(self, erro):
        self.busy = False
        self.btn_salvar.disabled = False
        self.set_status(f"❌ Erro ao salvar checklist: {erro}")

    def _voltar_e_atualizar(self):
        try:
            App.get_running_app().item_atual = {}
        except Exception:
            pass
        app = App.get_running_app()
        destino = getattr(app, "tela_origem_pendentes", "pendentes_hoje") or "pendentes_hoje"
        self.manager.current = destino
        Clock.schedule_once(lambda dt, destino=destino: self.manager.get_screen(destino).refresh(), 0.2)


class RetrabalhoScreen(BaseScreen):
    busy = BooleanProperty(False)
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        outer = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        self.add_widget(outer)

        topo = GradientCard(orientation="vertical", size_hint_y=None, height=dp(124), padding=dp(12), spacing=dp(8))
        outer.add_widget(topo)
        self.lbl_title = Label(text="Retrabalho", font_size="20sp", color=TEXT_LIGHT, bold=True, halign="left", valign="middle", size_hint_y=None, height=dp(30))
        self.lbl_title.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.lbl_user = Label(text="", font_size="12sp", color=(0.86, 0.92, 0.98, 1), halign="left", valign="middle", size_hint_y=None, height=dp(22))
        self.lbl_user.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        topo.add_widget(self.lbl_title)
        topo.add_widget(self.lbl_user)

        nav = BoxLayout(orientation="horizontal", spacing=dp(6), size_hint_y=None, height=dp(50))
        btn_hoje = StyledButton("Hoje", primary=False, size_hint_x=1)
        btn_hoje.bind(on_release=lambda *_: setattr(self.manager, "current", "pendentes_hoje"))
        btn_antigos = StyledButton("Pendentes", primary=False, size_hint_x=1.15)
        btn_antigos.bind(on_release=lambda *_: setattr(self.manager, "current", "pendentes"))
        btn_apontar = StyledButton("Apontar", primary=False, size_hint_x=1.05)
        btn_apontar.bind(on_release=lambda *_: setattr(self.manager, "current", "apontar"))
        btn_refresh = StyledButton("Atualizar", primary=False, size_hint_x=1.05)
        btn_refresh.bind(on_release=lambda *_: self.refresh())
        btn_sair = StyledButton("Sair", primary=False, size_hint_x=0.80)
        btn_sair.bind(on_release=lambda *_: self.logout())
        nav.add_widget(btn_hoje)
        nav.add_widget(btn_antigos)
        nav.add_widget(btn_apontar)
        nav.add_widget(btn_refresh)
        nav.add_widget(btn_sair)
        topo.add_widget(nav)

        info = Card(orientation="vertical", padding=dp(12), spacing=dp(6), size_hint_y=None, height=dp(78))
        outer.add_widget(info)
        self.status = StatusBox(text="Carregando fila de retrabalho...")
        info.add_widget(self.status)

        scroll = ScrollView(do_scroll_x=False)
        outer.add_widget(scroll)
        self.retrabalho_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8), padding=[0, 0, 0, dp(12)])
        self.retrabalho_box.bind(minimum_height=self.retrabalho_box.setter("height"))
        scroll.add_widget(self.retrabalho_box)

    def on_pre_enter(self, *args):
        app = App.get_running_app()
        self.lbl_user.text = f"Usuário TOTVS: {app.totvs_user or app.usuario or '-'} | Linha: {app.linha or '-'}"
        self.refresh()

    def logout(self):
        app = App.get_running_app()
        cfg = carregar_config_local()
        if app.totvs_user or app.usuario:
            cfg["ultimo_usuario"] = app.totvs_user or app.usuario
            cfg["ultimo_usuario_totvs"] = app.totvs_user or app.usuario
        if app.linha:
            cfg["ultima_linha"] = app.linha
        if app.pasta_padrao:
            cfg["pasta_padrao"] = app.pasta_padrao
        salvar_config_local(cfg)
        app.usuario = ""
        app.totvs_user = ""
        app.totvs_pass = ""
        app._biblioteca_token = ""
        self.manager.current = "login"

    def set_status(self, texto):
        self.status.text = texto

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.set_status(f"Buscando fila de RETRABALHO da linha {App.get_running_app().linha}...")
        self.retrabalho_box.clear_widgets()
        threading.Thread(target=self._worker_refresh, daemon=True).start()

    def _worker_refresh(self):
        try:
            app = App.get_running_app()
            rows = carregar_retrabalho_aberto(linha=app.linha)
            grupos = agrupar_retrabalho_por_produto(rows)
            Clock.schedule_once(lambda dt: self._render_retrabalho(grupos), 0)
        except Exception as e:
            erro_msg = str(e)
            Clock.schedule_once(lambda dt, erro_msg=erro_msg: self._render_erro(erro_msg), 0)

    def _render_erro(self, erro):
        self.busy = False
        self.set_status(f"Erro ao carregar retrabalho: {erro}\nConfira se a tabela fila_retrabalho_checklist foi criada no Supabase.")

    def _render_retrabalho(self, grupos):
        self.busy = False
        self.retrabalho_box.clear_widgets()
        if not grupos:
            self.set_status("Nenhum item em retrabalho para esta linha.")
            return
        self.set_status(f"{len(grupos)} produto(s) aguardando retrabalho. Corrija apenas o(s) item(ns) reprovado(s).")

        for grupo in grupos:
            itens_txt = ", ".join(_normaliza_codigo(x.get("item")) for x in grupo.get("itens", []))
            card = Card(orientation="horizontal", padding=dp(12), spacing=dp(8), size_hint_y=None, height=dp(96))
            texto = (
                f"[b]Série:[/b] {grupo.get('numero_serie')}   [color=D82222][b]RETRABALHO[/b][/color]\n"
                f"[b]OP:[/b] {grupo.get('op') or '-'}   [b]Tipo:[/b] {grupo.get('tipo_producao') or '-'}   [b]Criado:[/b] {grupo.get('data_fmt') or '-'}\n"
                f"[b]Itens:[/b] {itens_txt or '-'}"
            )
            lbl = Label(text=texto, markup=True, color=TEXT_DARK, halign="left", valign="middle", size_hint_x=0.70)
            lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            card.add_widget(lbl)
            btn = StyledButton("Revisar\nRetrabalho", primary=True, size_hint_x=0.30, height=dp(62))
            btn.bind(on_release=lambda _, x=grupo: self.abrir_retrabalho(x))
            card.add_widget(btn)
            self.retrabalho_box.add_widget(card)

    def abrir_retrabalho(self, grupo):
        app = App.get_running_app()
        app.retrabalho_atual = grupo
        self.manager.current = "retrabalho_checklist"


class RetrabalhoChecklistScreen(BaseScreen):
    busy = BooleanProperty(False)
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.question_cards = {}
        self.respostas = {}
        outer = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        self.add_widget(outer)

        topo = GradientCard(orientation="horizontal", size_hint_y=None, height=dp(94), padding=dp(16), spacing=dp(8))
        outer.add_widget(topo)
        left = BoxLayout(orientation="vertical")
        self.lbl_title = Label(text="Revisão do Retrabalho", font_size="22sp", color=TEXT_LIGHT, halign="left", valign="middle")
        self.lbl_title.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.lbl_info = Label(text="", font_size="13sp", color=(0.86, 0.92, 0.98, 1), halign="left", valign="middle")
        self.lbl_info.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        left.add_widget(self.lbl_title)
        left.add_widget(self.lbl_info)
        btn_voltar = StyledButton("Voltar", primary=False, size_hint_x=None, width=dp(100))
        btn_voltar.bind(on_release=lambda *_: self.voltar())
        topo.add_widget(left)
        topo.add_widget(btn_voltar)

        legenda = Card(orientation="vertical", padding=dp(10), spacing=dp(4), size_hint_y=None, height=dp(76))
        outer.add_widget(legenda)
        self.status = StatusBox(text="Aprove somente os itens corrigidos. Conforme libera o produto na aba APONTAR.")
        legenda.add_widget(self.status)

        scroll = ScrollView(do_scroll_x=False)
        outer.add_widget(scroll)
        self.content = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(10), padding=[0, 0, 0, dp(14)])
        self.content.bind(minimum_height=self.content.setter("height"))
        scroll.add_widget(self.content)

    def on_pre_enter(self, *args):
        self.montar_retrabalho()

    def set_status(self, texto):
        self.status.text = texto

    def voltar(self):
        if not self.busy:
            self.manager.current = "retrabalho"

    def montar_retrabalho(self):
        app = App.get_running_app()
        grupo = getattr(app, "retrabalho_atual", {}) or {}
        numero_serie = _normaliza_codigo(grupo.get("numero_serie"))
        op = normalizar_op_totvs(grupo.get("op"))
        tipo = _normaliza_codigo(grupo.get("tipo_producao")).upper()
        self.lbl_info.text = f"Série: {numero_serie} | OP: {op or '-'} | Tipo: {tipo or '-'}"
        self.content.clear_widgets()
        self.question_cards = {}
        self.respostas = {}

        itens = grupo.get("itens") or []
        for idx, row in enumerate(itens, start=1):
            pergunta = _normaliza_codigo(row.get("pergunta")) or _normaliza_codigo(row.get("item")) or f"ITEM_{idx}"
            obs = _normaliza_codigo(row.get("observacao_origem"))
            if obs:
                pergunta = f"{pergunta}\nObs. origem: {obs}"
            qcard = QuestionCard(idx, pergunta, on_change=self._on_resposta_change, tipo_producao=tipo)
            self.question_cards[idx] = qcard
            self.content.add_widget(qcard)

        botoes = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(10))
        self.btn_salvar = StyledButton("Salvar Retrabalho", primary=True)
        self.btn_salvar.bind(on_release=lambda *_: self.salvar())
        btn_cancelar = StyledButton("Cancelar", primary=False)
        btn_cancelar.bind(on_release=lambda *_: self.voltar())
        botoes.add_widget(self.btn_salvar)
        botoes.add_widget(btn_cancelar)
        self.content.add_widget(botoes)

    def _on_resposta_change(self, idx, emoji):
        self.respostas[idx] = emoji

    def salvar(self):
        if self.busy:
            return
        app = App.get_running_app()
        grupo = getattr(app, "retrabalho_atual", {}) or {}
        itens = grupo.get("itens") or []
        faltantes = [idx for idx in range(1, len(itens) + 1) if not self.respostas.get(idx)]
        if faltantes:
            self.set_status(f"⚠️ Responda todos os itens do retrabalho. Falta(m): {', '.join(str(x) for x in faltantes)}")
            return
        complementos = {idx: qcard.get_complemento() for idx, qcard in self.question_cards.items()}
        self.busy = True
        self.btn_salvar.disabled = True
        self.set_status("Salvando retrabalho e avaliando liberação para APONTAR...")
        threading.Thread(target=self._worker_salvar, args=(grupo, dict(self.respostas), complementos, app.usuario), daemon=True).start()

    def _worker_salvar(self, grupo, respostas, complementos, usuario):
        try:
            itens = grupo.get("itens") or []
            todos_conformes = True
            for idx, row in enumerate(itens, start=1):
                status_txt = status_emoji_para_texto(respostas.get(idx))
                conforme = status_txt == "Conforme" or status_txt == "N/A"
                if not conforme:
                    todos_conformes = False
                payload = {
                    "status_item": "CONFORME" if conforme else "NAO_CONFORME",
                    "status_retrabalho": "APROVADO" if conforme else "REPROVADO_NOVAMENTE",
                    "observacao_correcao": normalizar_texto(complementos.get(idx, "")),
                    "usuario_correcao": _normaliza_codigo(usuario),
                    "corrigido_em": _agora_utc_iso(),
                }
                supabase_patch(TABELA_RETRABALHO_CHECKLIST, {"id": f"eq.{int(row.get('id'))}"}, payload)

            if todos_conformes:
                mensagem = "Retrabalho APROVADO. Produto liberado na aba APONTAR."
            else:
                mensagem = "Retrabalho salvo, mas ainda existe item NÃO CONFORME. Produto continua bloqueado."
            Clock.schedule_once(lambda dt, mensagem=mensagem: self._salvo_ok(mensagem), 0)
        except Exception as e:
            erro_msg = str(e)
            Clock.schedule_once(lambda dt, erro_msg=erro_msg: self._salvo_erro(erro_msg), 0)

    def _salvo_ok(self, mensagem):
        self.busy = False
        self.btn_salvar.disabled = False
        self.set_status(mensagem)
        Clock.schedule_once(lambda dt: self._voltar_e_atualizar(), 2.2)

    def _salvo_erro(self, erro):
        self.busy = False
        self.btn_salvar.disabled = False
        self.set_status(f"❌ Erro ao salvar retrabalho: {erro}")

    def _voltar_e_atualizar(self):
        try:
            App.get_running_app().retrabalho_atual = {}
        except Exception:
            pass
        self.manager.current = "retrabalho"
        Clock.schedule_once(lambda dt: self.manager.get_screen("retrabalho").refresh(), 0.2)


class ChecklistRevisaoApp(App):
    usuario = StringProperty("")
    totvs_user = StringProperty("")
    totvs_pass = StringProperty("")
    linha = StringProperty("MANGA_PNM")
    pasta_padrao = StringProperty("")
    item_atual = {}
    retrabalho_atual = {}
    tela_origem_pendentes = StringProperty("pendentes_hoje")
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.last_activity = time.monotonic()
        self.sm = None

    def build(self):
        self.title = "Checklist de Revisão"
        cfg_login = carregar_config_local()
        self.pasta_padrao = cfg_login.get("pasta_padrao", "")
        self.totvs_user = (
            normalizar_texto(cfg_login.get("ultimo_usuario_totvs", ""))
            or normalizar_texto(cfg_login.get("ultimo_usuario", ""))
        )
        self.usuario = self.totvs_user
        self.totvs_pass = ""
        self.linha = normalizar_texto(cfg_login.get("ultima_linha", "MANGA_PNM")).upper() or "MANGA_PNM"
        Window.softinput_mode = "below_target"
        Window.bind(on_key_down=self._on_window_key_down)
        self.sm = ScreenManager()
        self.sm.add_widget(LoginScreen(name="login"))
        self.sm.add_widget(PendentesScreen(name="pendentes_hoje", modo="HOJE"))
        self.sm.add_widget(PendentesScreen(name="pendentes", modo="ANTIGOS"))
        self.sm.add_widget(PendentesScreen(name="apontar", modo="APONTAR"))
        self.sm.add_widget(RetrabalhoScreen(name="retrabalho"))
        self.sm.add_widget(ChecklistScreen(name="checklist"))
        self.sm.add_widget(RetrabalhoChecklistScreen(name="retrabalho_checklist"))
        Clock.schedule_interval(self._check_inactivity, 1)
        return self.sm

    def _on_window_key_down(self, *args):
        self.register_activity()
        return False

    def register_activity(self):
        self.last_activity = time.monotonic()

    def _check_inactivity(self, dt):
        if not self.sm or self.sm.current == "login":
            return
        if not self.totvs_user or not self.totvs_pass:
            return
        if time.monotonic() - self.last_activity >= INACTIVITY_TIMEOUT_SEC:
            self.force_logout("Sessão expirada após 30 minutos de inatividade.")

    def force_logout(self, msg="Sessão encerrada."):
        cfg = carregar_config_local()
        usuario_salvar = self.totvs_user or self.usuario
        if usuario_salvar:
            cfg["ultimo_usuario"] = usuario_salvar
            cfg["ultimo_usuario_totvs"] = usuario_salvar
        if self.linha:
            cfg["ultima_linha"] = self.linha
        if self.pasta_padrao:
            cfg["pasta_padrao"] = self.pasta_padrao
        salvar_config_local(cfg)
        self.usuario = ""
        self.totvs_user = ""
        self.totvs_pass = ""
        self._biblioteca_token = ""
        self.register_activity()
        if self.sm:
            login = self.sm.get_screen("login")
            login.totvs_pass.text = ""
            login.show_status(msg)
            self.sm.current = "login"
            Clock.schedule_once(lambda dt: login.force_focus_login(), 0.10)


if __name__ == "__main__":
    ChecklistRevisaoApp().run()
