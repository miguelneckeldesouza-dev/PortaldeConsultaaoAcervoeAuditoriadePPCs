# -*- coding: utf-8 -*-
"""
Portal Academico de Gestao e Auditoria Bibliografica (PPCs)
Aplicacao web Streamlit para biblioteca universitaria:
Pesquisa no acervo + leitura de ementario (PDF) + acervo (JSON) -> CSV e PDF.
"""
import io
import json
import os
import re
import unicodedata
from collections import defaultdict

import pandas as pd
import pdfplumber
import streamlit as st
from rapidfuzz import fuzz, process
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

st.set_page_config(
    page_title="Sistema Integrado de Bibliotecas | Auditoria PPC",
    page_icon="🏛️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# --------------------------- Nova Identidade Visual (Verde-Esmeralda & Dourado Acadêmico) ---------------------------
st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Merriweather:wght@700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', sans-serif;
            color: #1c2826;
        }
        .stApp {
            background-color: #f6f8f7;
        }
        [data-testid="stSidebar"] {
            background-color: #eef3f0;
            border-right: 1px solid #d5e0da;
        }
        .acad-topbar {
            background: linear-gradient(120deg, #0d3b2e 0%, #165b47 60%, #1e735a 100%);
            border-bottom: 4px solid #c59b27;
            color: #ffffff;
            padding: 1.6rem 2rem;
            border-radius: 14px;
            margin-bottom: 1.2rem;
            box-shadow: 0 6px 20px rgba(13, 59, 46, 0.14);
        }
        .acad-kicker {
            text-transform: uppercase;
            letter-spacing: 1.5px;
            font-size: 0.75rem;
            font-weight: 700;
            color: #f3d27a;
            margin-bottom: 0.35rem;
        }
        .acad-topbar h1 {
            font-family: 'Merriweather', serif;
            color: #ffffff !important;
            font-size: 1.75rem;
            margin: 0 0 0.4rem 0;
            font-weight: 700;
        }
        .acad-topbar p {
            color: #dcebe5;
            margin: 0;
            font-size: 0.95rem;
        }
        .download-card {
            background: linear-gradient(90deg, #fdfbf4 0%, #f5efe0 100%);
            border: 1px solid #e6d39c;
            border-left: 6px solid #c59b27;
            padding: 1.15rem 1.4rem;
            border-radius: 10px;
            margin: 1rem 0;
        }
        .download-card h4 {
            margin: 0 0 0.3rem 0;
            color: #5c4508;
            font-size: 1.05rem;
        }
        .download-card p {
            margin: 0;
            color: #4a3a10;
            font-size: 0.92rem;
        }
        .acad-badge {
            display: inline-block;
            padding: 0.2rem 0.65rem;
            border-radius: 6px;
            font-size: 0.75rem;
            font-weight: 600;
            letter-spacing: 0.3px;
            margin-left: 0.5rem;
            vertical-align: middle;
        }
        .badge-fisico {
            background-color: #e3f2ec;
            color: #0d4a38;
            border: 1px solid #a7d7c5;
        }
        .badge-virtual {
            background-color: #fef6e0;
            color: #7c5806;
            border: 1px solid #edd082;
        }
        .badge-ambos {
            background-color: #e8eef5;
            color: #1f3b5c;
            border: 1px solid #b5c7de;
        }
        .book-meta-box {
            background-color: #f9fbfa;
            border-radius: 8px;
            padding: 0.65rem 0.9rem;
            border: 1px solid #e4ece8;
            margin-top: 0.4rem;
            font-size: 0.88rem;
        }
        .stButton > button[kind="primary"] {
            background-color: #124e3d;
            border-color: #124e3d;
            color: #ffffff;
            font-weight: 600;
            border-radius: 8px;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: #0b3529;
            border-color: #0b3529;
        }
        div[role="radiogroup"] {
            background-color: #ffffff;
            padding: 0.4rem;
            border-radius: 10px;
            border: 1px solid #dce5e0;
            justify-content: center;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

# Mapa de palavras-chave por matéria para facilitar filtragem temática
MATERIAS_PALAVRAS_CHAVE = {
    "Todas as matérias": [],
    "Cálculo": ["CALCULO", "DERIVADA", "INTEGRAL", "LIMITE", "EQUACOES DIFERENCIAIS", "STEWART", "GUIDORIZZI", "THOMAS"],
    "Resistência dos Materiais": ["RESISTENCIA DOS MATERIAIS", "MECANICA DOS SOLIDOS", "HIBBELER", "BEER", "JOHNSTON", "TENSAO", "DEFORMACAO"],
    "Física": ["FISICA", "MECANICA", "TERMODINAMICA", "ELETROMAGNETISMO", "HALLIDAY", "RESNICK", "SEARS", "ZEMANSKY", "TIPLER"],
    "Álgebra Linear e Geometria": ["ALGEBRA LINEAR", "GEOMETRIA ANALITICA", "VETORES", "MATRIZES", "BOLDRINI", "STEINBRUCH", "WINTERLE"],
    "Probabilidade e Estatística": ["PROBABILIDADE", "ESTATISTICA", "VARIAVEL ALEATORIA", "MONTGOMERY", "BUSSAB", "MORETTIN"],
    "Química": ["QUIMICA", "ATKINS", "BROWN", "RUSSELL", "ORGANICA", "INORGANICA"],
    "Algoritmos e Programação": ["ALGORITMO", "PROGRAMACAO", "PYTHON", "JAVA", "ESTRUTURA DE DADOS", "CORMEN", "DEITEL"],
}

# --------------------------- Normalização ---------------------------------
def sem_acento(valor):
    valor = str(valor or "")
    return "".join(
        c for c in unicodedata.normalize("NFKD", valor) if not unicodedata.combining(c)
    )


def normalizar(valor):
    valor = sem_acento(valor).upper()
    valor = re.sub(r"[^A-Z0-9]+", " ", valor)
    return re.sub(r"\s+", " ", valor).strip()


def normalizar_isbn(valor):
    return re.sub(r"[^0-9Xx]", "", str(valor or "")).upper()


def limpar_linha(linha):
    linha = "".join(ch for ch in str(linha or "") if ord(ch) >= 32)
    return re.sub(r"\s+", " ", linha).strip()


def extrair_inteiro(valor):
    digitos = re.sub(r"\D", "", str(valor or ""))
    return int(digitos) if digitos else 0


# --------------------------- Leitura do PDF -------------------------------
def extrair_texto_pdf(pdf_bytes):
    paginas = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pagina in pdf.pages:
            paginas.append(pagina.extract_text(x_tolerance=2, y_tolerance=3) or "")
    return "\n".join(paginas)


def separar_referencias(bloco):
    """Divide o bloco de bibliografia em referências, inclusive as que não têm ISBN."""
    linhas = [limpar_linha(x) for x in bloco.splitlines()]
    linhas = [x for x in linhas if x and not re.match(r"^[\^_]*\s*\d+\s*[\^_]*$", x)]
    referencias, atual = [], []

    inicio_autor = re.compile(
        r"^(?:[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ][A-ZÁÉÍÓÚÂÊÔÃÕÇÜ'’-]+|[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ])\s*,"
    )
    for linha in linhas:
        if re.match(
            r"^(UNIVERSIDADE FEDERAL|PRÓ.REITORIA|DIRETORIA DE ENSINO|APÊNDICE|Componente Curricular)",
            linha,
            re.I,
        ):
            continue
        if inicio_autor.match(linha) and atual:
            texto_atual = " ".join(atual).strip()
            if (
                re.search(r"ISBN\s*[:.]?\s*[\dXx\-]{8,}", texto_atual, re.I)
                or (re.search(r"\b(?:19|20)\d{2}\b", texto_atual) and texto_atual.rstrip().endswith("."))
            ):
                referencias.append(texto_atual)
                atual = []
        atual.append(linha)
        if re.search(r"\bISBN\s*[:.]?\s*[0-9Xx][0-9Xx\-\ ]{8,}", " ".join(atual), re.I):
            referencias.append(" ".join(atual).strip())
            atual = []
    if atual:
        referencias.append(" ".join(atual).strip())

    saida = []
    for ref in referencias:
        ref = re.sub(r"\s+", " ", ref).strip(" .")
        if len(ref) > 18 and (not saida or normalizar(ref) != normalizar(saida[-1])):
            saida.append(ref)
    return saida


def extrair_bibliografia(pdf_bytes):
    texto = extrair_texto_pdf(pdf_bytes)
    linhas = texto.splitlines()
    disciplinas = []
    disciplina_atual = "Disciplina não identificada"
    tipo_atual = None
    bloco = []
    registros = []

    def finalizar_bloco():
        nonlocal bloco
        if tipo_atual and bloco:
            for ref in separar_referencias("\n".join(bloco)):
                registros.append(
                    {
                        "Disciplina": disciplina_atual,
                        "Tipo de Bibliografia": tipo_atual,
                        "Referência Extraída": ref,
                    }
                )
        bloco = []

    i = 0
    while i < len(linhas):
        linha = limpar_linha(linhas[i])
        if not linha:
            i += 1
            continue

        if re.search(r"Componente Curricular", linha, re.I):
            finalizar_bloco()
            tipo_atual = None
            j = i + 1
            while j < len(linhas):
                candidato = limpar_linha(linhas[j])
                if candidato and not re.search(
                    r"^(UNIVERSIDADE|PRÓ.REITORIA|DIRETORIA|Unidade Acadêmica|Carga Horária)$",
                    candidato,
                    re.I,
                ):
                    disciplina_atual = candidato
                    disciplinas.append(candidato)
                    break
                j += 1
            i += 1
            continue

        if re.search(r"BIBLIOGRAFIA\s+BÁSICA", linha, re.I):
            finalizar_bloco()
            tipo_atual = "Básica"
            i += 1
            continue
        if re.search(r"BIBLIOGRAFIA\s+COMPLEMENTAR", linha, re.I):
            finalizar_bloco()
            tipo_atual = "Complementar"
            i += 1
            continue

        if tipo_atual and re.search(r"Componente Curricular", linha, re.I):
            finalizar_bloco()
            tipo_atual = None
        elif tipo_atual:
            bloco.append(linha)
        i += 1

    finalizar_bloco()
    return registros, sorted(set(disciplinas)), texto


# --------------------------- Acervo ---------------------------------------
@st.cache_data(show_spinner=False)
def carregar_acervo(json_bytes):
    dados = json.loads(json_bytes.decode("utf-8-sig"))
    if isinstance(dados, dict):
        for chave in ("acervo", "livros", "dados", "items"):
            if isinstance(dados.get(chave), list):
                dados = dados[chave]
                break
    if not isinstance(dados, list):
        raise ValueError("O JSON precisa conter uma lista de obras.")
    return dados


def campo(obra, *nomes):
    for nome in nomes:
        if obra.get(nome) not in (None, ""):
            return str(obra.get(nome))
    return ""


def titulo_da_referencia(ref):
    partes = re.split(r"\.\s+", ref, maxsplit=1)
    texto = partes[1] if len(partes) > 1 else ref
    texto = re.sub(r"\bISBN\b.*$", "", texto, flags=re.I)
    texto = re.sub(r"\b\d+\s*p\.?.*$", "", texto, flags=re.I)
    texto = re.sub(r"\b\d+\s*v\.?.*$", "", texto, flags=re.I)
    return texto.strip(" .,:;")


def validar_formato(ref):
    """Validação mínima e auditável, sem afirmar conformidade ABNT integral."""
    checks = {
        "autoria": bool(re.match(r"^[^,.;]{2,}(?:,|\.|;)", ref)),
        "titulo": len(titulo_da_referencia(ref)) >= 3,
        "local_editora": bool(
            re.search(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ][^.;:]{1,50}:\s*[^,.;]{2,}", ref)
        ),
        "ano": bool(re.search(r"\b(?:19|20)\d{2}\b", ref)),
        "isbn_opcional": True,
    }
    return all(checks.values()), checks


@st.cache_data(show_spinner=False)
def preparar_acervo_cache(json_bytes):
    obras = carregar_acervo(json_bytes)
    indice_isbn = defaultdict(list)
    titulos = []
    metadados = []
    for obra in obras:
        titulo = campo(obra, "TÍTULO", "titulo", "Título")
        if not titulo:
            continue
        tit_norm = normalizar(titulo)
        tipo = normalizar(campo(obra, "TIPO_ACERVO", "tipo"))
        isbn = normalizar_isbn(campo(obra, "ISBN", "isbn"))
        item = {
            "titulo": titulo,
            "subtitulo": campo(obra, "SUBTÍTULO", "SUBTITULO", "subtitulo"),
            "autor": campo(obra, "AUTOR (A)", "AUTOR", "autor"),
            "assunto": campo(obra, "ASSUNTO", "MATERIA", "MATÉRIA", "AREA", "ÁREA", "assunto", "materia"),
            "tipo": (
                "Físico"
                if "FISICO" in tipo
                else ("Virtual" if "VIRTUAL" in tipo else tipo.title())
            ),
            "exemplares": campo(obra, "EXEMPLARES", "exemplares"),
            "isbn": isbn,
            "editora": campo(obra, "EDITORA/SELO", "EDITORA", "editora"),
            "ano": campo(obra, "ANO DE PUBLICAÇÃO", "ANO", "ano"),
            "abnt": campo(obra, "ABNT", "abnt"),
            "localizacao": campo(obra, "LOCALIZACAO", "LOCALIZAÇÃO", "localizacao"),
            "capa": campo(obra, "IMAGEM DA CAPA", "capa"),
            "normalizado": tit_norm,
        }
        metadados.append(item)
        titulos.append(tit_norm)
        if isbn:
            indice_isbn[isbn].append(item)
    return obras, dict(indice_isbn), titulos, metadados


def consolidar_achados(achados, criterio):
    tipos = sorted(set(x["tipo"] for x in achados if x.get("tipo")))
    total = sum(
        extrair_inteiro(x.get("exemplares"))
        for x in achados
        if x.get("tipo") == "Físico"
    )
    principal = dict(achados[0])
    principal["tipo"] = " + ".join(tipos) if tipos else principal.get("tipo", "")
    principal["exemplares"] = str(total)
    principal["criterio"] = criterio
    return principal, 100


def cruzar_com_acervo(ref, indice_isbn, titulos, metadados):
    """Localiza uma referência por ISBN ou similaridade de título, subtítulo e autoria."""
    isbns = re.findall(r"\bISBN\s*[:.]?\s*([0-9Xx][0-9Xx\-\ ]{8,})", ref, re.I)
    for isbn_raw in isbns:
        isbn = normalizar_isbn(isbn_raw)
        if isbn in indice_isbn:
            return consolidar_achados(indice_isbn[isbn], "ISBN")

    titulo = normalizar(titulo_da_referencia(ref))
    referencia_norm = normalizar(ref)
    if not titulos or not (titulo or referencia_norm):
        return None, 0

    consultas = [q for q in (titulo, referencia_norm) if q]
    melhor = (None, 0)
    for consulta in consultas:
        candidatos = process.extract(consulta, titulos, scorer=fuzz.token_set_ratio, limit=5)
        for _, nota, pos in candidatos:
            item = metadados[pos]
            autor_norm = normalizar(item.get("autor", ""))
            subtitulo_norm = normalizar(item.get("subtitulo", ""))
            score = float(nota)
            if autor_norm:
                sobrenomes = [p for p in autor_norm.split() if len(p) > 3]
                if any(p in referencia_norm for p in sobrenomes[-3:]):
                    score = min(100, score + 4)
            if subtitulo_norm and subtitulo_norm in referencia_norm:
                score = min(100, score + 3)
            if score > melhor[1]:
                melhor = (item, score)

    item, score = melhor
    if item and score >= 78:
        return item, round(score, 1)
    return None, round(score, 1)


# --------------------------- Processamento --------------------------------
@st.cache_data(show_spinner=False)
def processar_cache(pdf_bytes, json_bytes):
    registros, disciplinas, texto_pdf = extrair_bibliografia(pdf_bytes)
    obras, indice_isbn, titulos, metadados = preparar_acervo_cache(json_bytes)

    resultados = []
    for reg in registros:
        ref = reg["Referência Extraída"]
        valido, checks = validar_formato(ref)
        obra, score = cruzar_com_acervo(ref, indice_isbn, titulos, metadados)
        resultados.append(
            {
                **reg,
                "Formato Válido?": "Sim" if valido else "Não",
                "Presente no Acervo?": "Sim" if obra else "Não",
                "Tipo de Acervo": obra["tipo"] if obra else "Inexistente",
                "Exemplares Físicos (Qtd)": (
                    obra["exemplares"]
                    if obra
                    and obra["tipo"] in ("Físico", "Físico + Virtual", "Virtual + Físico")
                    else ("0" if not obra else obra["exemplares"])
                ),
                "Obra no Acervo": obra["titulo"] if obra else "",
                "Similaridade": round(score, 1),
                "Detalhe Validação": ", ".join(
                    k for k, v in checks.items() if not v and k != "isbn_opcional"
                ),
            }
        )
    return pd.DataFrame(resultados), obras, disciplinas, texto_pdf


def relatorio_pdf(df, nome_curso="Ementário analisado"):
    verde_escuro = colors.HexColor("#0D3B2E")
    verde_medio = colors.HexColor("#165B47")
    verde_claro = colors.HexColor("#EEF5F2")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=1.2 * cm,
        leftMargin=1.2 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.2 * cm,
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="TituloCentro",
            parent=styles["Title"],
            alignment=TA_CENTER,
            fontSize=16,
            leading=20,
            textColor=verde_escuro,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Pequeno",
            parent=styles["BodyText"],
            fontSize=7,
            leading=9,
            wordWrap="CJK",
        )
    )
    story = [
        Paragraph("Relatório Técnico de Auditoria Bibliográfica — Sistema de Bibliotecas", styles["TituloCentro"]),
        Paragraph(nome_curso, styles["Heading2"]),
        Spacer(1, 8),
    ]
    if df.empty:
        story.append(
            Paragraph("Nenhuma referência bibliográfica foi extraída do PDF.", styles["BodyText"])
        )
        doc.build(story)
        return buffer.getvalue()

    total = len(df)
    resumo = [
        ["Indicador", "Quantidade"],
        ["Referências extraídas", total],
        ["Referências presentes no acervo", int((df["Presente no Acervo?"] == "Sim").sum())],
        ["Referências ausentes", int((df["Presente no Acervo?"] == "Não").sum())],
        ["Referências com formato válido", int((df["Formato Válido?"] == "Sim").sum())],
        ["Referências com formatação pendente", int((df["Formato Válido?"] == "Não").sum())],
        ["Disciplinas identificadas", df["Disciplina"].nunique()],
    ]
    t = Table(resumo, colWidths=[9 * cm, 4 * cm])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), verde_escuro),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, verde_claro]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C2D6CE")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story += [t, Spacer(1, 12), Paragraph("Frequência de citação por obra", styles["Heading2"])]

    freq = df.assign(
        _obra=df["Obra no Acervo"].where(
            df["Obra no Acervo"] != "", df["Referência Extraída"].str.slice(0, 100)
        )
    )
    agrupado = (
        freq.groupby("_obra")
        .agg(
            Disciplinas=("Disciplina", "nunique"),
            Basica=("Tipo de Bibliografia", lambda x: (x == "Básica").sum()),
            Complementar=("Tipo de Bibliografia", lambda x: (x == "Complementar").sum()),
            Fisicos=(
                "Exemplares Físicos (Qtd)",
                lambda x: max([extrair_inteiro(v) for v in x], default=0),
            ),
        )
        .reset_index()
        .sort_values(["Disciplinas", "Basica", "Complementar"], ascending=False)
    )
    dados = [["Obra", "Disciplinas", "Básica", "Complementar", "Exemplares físicos"]]
    for _, r in agrupado.iterrows():
        dados.append(
            [
                Paragraph(str(r["_obra"])[:115], styles["Pequeno"]),
                str(r["Disciplinas"]),
                str(r["Basica"]),
                str(r["Complementar"]),
                str(r["Fisicos"]),
            ]
        )
    tab = Table(dados, repeatRows=1, colWidths=[15 * cm, 2.2 * cm, 2 * cm, 2.5 * cm, 3 * cm])
    tab.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), verde_escuro),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, verde_claro]),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#C2D6CE")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story += [tab, PageBreak(), Paragraph("Inconsistências e pendências", styles["Heading2"])]

    for titulo, filtro in [
        ("Obras/disciplinas ausentes do acervo", df["Presente no Acervo?"] == "Não"),
        ("Referências com formatação pendente", df["Formato Válido?"] == "Não"),
    ]:
        story.append(Paragraph(titulo, styles["Heading3"]))
        subset = df[filtro]
        if subset.empty:
            story.append(Paragraph("Nenhuma pendência identificada.", styles["BodyText"]))
        else:
            rows = [["Disciplina", "Bibliografia", "Referência"]]
            for _, r in subset.iterrows():
                rows.append(
                    [
                        Paragraph(str(r["Disciplina"]), styles["Pequeno"]),
                        str(r["Tipo de Bibliografia"]),
                        Paragraph(str(r["Referência Extraída"])[:450], styles["Pequeno"]),
                    ]
                )
            tt = Table(rows, repeatRows=1, colWidths=[5 * cm, 3 * cm, 17 * cm])
            tt.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), verde_medio),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, verde_claro]),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#C2D6CE")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("FONTSIZE", (0, 0), (-1, -1), 7),
                        ("PADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story += [tt, Spacer(1, 10)]
    doc.build(story)
    return buffer.getvalue()


def render_badge_tipo(tipo_str):
    t = (tipo_str or "").lower()
    if "físico" in t and "virtual" in t:
        return '<span class="acad-badge badge-ambos">Físico + Digital</span>'
    if "físico" in t:
        return '<span class="acad-badge badge-fisico">Exemplar Físico</span>'
    if "virtual" in t:
        return '<span class="acad-badge badge-virtual">Acervo Digital</span>'
    return ""


# --------------------------- Cabeçalho Institucional ----------------------
st.markdown(
    """
    <div class="acad-topbar">
        <div class="acad-kicker">Sistema Integrado de Bibliotecas Universitárias</div>
        <h1>🏛️ Portal de Consulta ao Acervo e Auditoria de PPCs</h1>
        <p>Plataforma acadêmica para pesquisa bibliográfica e verificação automatizada de ementários de graduação.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# 1. Carregamento automático ou invisível após upload do Acervo JSON
if "acervo_bytes" not in st.session_state:
    if os.path.exists("acervo.json"):
        with open("acervo.json", "rb") as f:
            st.session_state["acervo_bytes"] = f.read()
            st.session_state["acervo_nome"] = "acervo.json"

if "acervo_bytes" not in st.session_state:
    c_left, c_center, c_right = st.columns([1, 2, 1])
    with c_center:
        st.markdown("### 🗂️ Inicialização da Base Bibliográfica")
        st.info(
            "Para ativar o portal, carregue o arquivo JSON contendo o catálogo da biblioteca. "
            "Após o carregamento, o painel de importação será ocultado automaticamente."
        )
        upload_inicial = st.file_uploader(
            "Arquivo do Acervo Institucional (.json)",
            type=["json"],
            key="uploader_json_inicial",
        )
        if upload_inicial is not None:
            st.session_state["acervo_bytes"] = upload_inicial.getvalue()
            st.session_state["acervo_nome"] = upload_inicial.name
            st.rerun()
    st.stop()

try:
    obras, indice_isbn, titulos, metadados = preparar_acervo_cache(st.session_state["acervo_bytes"])
except Exception as erro:
    st.error(f"Não foi possível ler o JSON do acervo: {erro}")
    del st.session_state["acervo_bytes"]
    st.stop()

if not metadados:
    st.error("O arquivo JSON foi lido, mas não foram encontrados registros com título.")
    del st.session_state["acervo_bytes"]
    st.stop()

# Barra Superior de Indicadores do Acervo
total_fisicos_base = sum(
    extrair_inteiro(x.get("exemplares")) for x in metadados if x.get("tipo") == "Físico"
)
total_virtuais_base = sum(1 for x in metadados if x.get("tipo") == "Virtual")

col_stat1, col_stat2, col_stat3, col_stat4 = st.columns([1.2, 1.2, 1.2, 1])
col_stat1.metric("📚 Títulos no Catálogo", f"{len(metadados):,}")
col_stat2.metric("📖 Exemplares Físicos", f"{total_fisicos_base:,}")
col_stat3.metric("💻 Títulos Virtuais", f"{total_virtuais_base:,}")
with col_stat4:
    st.write("")
    if st.button("🔄 Substituir Base JSON", use_container_width=True):
        del st.session_state["acervo_bytes"]
        st.session_state.pop("resultado_ementario", None)
        st.session_state.pop("mostrar_detalhes_auditoria", None)
        st.rerun()

# Mapeia livros já vinculados a disciplinas caso um ementário tenha sido auditado
mapa_obra_disciplinas = defaultdict(set)
if "resultado_ementario" in st.session_state:
    df_aud, _, _ = st.session_state["resultado_ementario"]
    for _, row in df_aud[df_aud["Presente no Acervo?"] == "Sim"].iterrows():
        mapa_obra_disciplinas[normalizar(row["Obra no Acervo"])].add(row["Disciplina"])

# --------------------------- Menu Horizontal Central ----------------------
secao_ativa = st.radio(
    "Navegação do Portal",
    [
        "🔍 Pesquisa no Acervo",
        "📋 Auditoria de Ementário (PPC)",
        "🗂️ Catálogo Geral",
    ],
    horizontal=True,
    label_visibility="collapsed",
)

st.markdown("<br>", unsafe_allow_html=True)

# --------------------------- SEÇÃO 1: PESQUISA ----------------------------
if secao_ativa == "🔍 Pesquisa no Acervo":
    col_filtros, col_resultados = st.columns([1, 2.6], gap="large")

    with col_filtros:
        with st.container(border=True):
            st.markdown("#### 🎯 Parâmetros de Busca")
            termo = st.text_input(
                "Termo, iniciais ou ISBN",
                placeholder="Ex.: calc, resis, hib, 978...",
                help="A busca ignora acentos e reconhece as primeiras letras do título ou autor.",
            )
            materia_selecionada = st.selectbox(
                "Matéria / Disciplina",
                list(MATERIAS_PALAVRAS_CHAVE.keys()),
            )
            tipo_busca = st.radio(
                "Modalidade do Acervo",
                ["Todos", "Físico", "Virtual"],
                horizontal=True,
            )
            apenas_disponiveis = st.checkbox("Somente com exemplares físicos (> 0)", value=False)
            ordenar = st.selectbox("Ordenação", ["Relevância", "Título (A-Z)", "Ano (mais recente)"])
            limite = st.select_slider("Máximo de obras exibidas", options=[10, 20, 50, 100], value=20)

    with col_resultados:
        if termo.strip() or materia_selecionada != "Todas as matérias":
            q = normalizar(termo)
            palavras_materia = MATERIAS_PALAVRAS_CHAVE.get(materia_selecionada, [])
            resultados_busca = []

            for item in metadados:
                if tipo_busca != "Todos" and item.get("tipo") != tipo_busca:
                    continue
                if apenas_disponiveis and extrair_inteiro(item.get("exemplares")) <= 0:
                    continue

                tit_norm = item["normalizado"]
                autor_norm = normalizar(item.get("autor", ""))
                sub_norm = normalizar(item.get("subtitulo", ""))
                assunto_norm = normalizar(item.get("assunto", ""))
                disc_vinculadas = " ".join(mapa_obra_disciplinas.get(tit_norm, []))
                texto_completo = normalizar(
                    f"{tit_norm} {sub_norm} {autor_norm} {assunto_norm} {disc_vinculadas} {item.get('editora', '')} {item.get('isbn', '')}"
                )

                if palavras_materia:
                    if not any(kw in texto_completo for kw in palavras_materia):
                        continue

                score = 0.0
                if q:
                    palavras_texto = texto_completo.split()
                    bate_inicial = (
                        tit_norm.startswith(q)
                        or autor_norm.startswith(q)
                        or any(p.startswith(q) for p in palavras_texto)
                    )

                    if tit_norm.startswith(q):
                        score = 100.0
                    elif bate_inicial:
                        score = 95.0
                    elif q in texto_completo:
                        score = 90.0
                    else:
                        score_titulo = fuzz.WRatio(q, tit_norm)
                        score_geral = fuzz.token_set_ratio(q, texto_completo)
                        score = max(score_titulo, score_geral)

                    if score < 40:
                        continue
                else:
                    score = 100.0 if any(kw in tit_norm for kw in palavras_materia) else 85.0

                resultados_busca.append({**item, "relevancia": round(score, 1)})

            if ordenar == "Título (A-Z)":
                resultados_busca.sort(key=lambda x: x["normalizado"])
            elif ordenar == "Ano (mais recente)":
                resultados_busca.sort(
                    key=lambda x: (x.get("ano", ""), x["normalizado"]), reverse=True
                )
            else:
                resultados_busca.sort(key=lambda x: (-x["relevancia"], x["normalizado"]))

            resultados_busca = resultados_busca[:limite]
            st.markdown(f"#### Resultados da Pesquisa ({len(resultados_busca)} obra(s))")

            if not resultados_busca:
                st.warning("Nenhuma obra localizada com os critérios selecionados. Tente outras iniciais ou matéria.")

            for n, item in enumerate(resultados_busca, start=1):
                with st.container(border=True):
                    c_info, c_capa = st.columns([5, 1])
                    with c_info:
                        st.markdown(
                            f"**{n}. {item['titulo']}** {render_badge_tipo(item.get('tipo'))}",
                            unsafe_allow_html=True,
                        )
                        if item.get("subtitulo"):
                            st.caption(item["subtitulo"])

                        st.markdown(
                            f"""
                            <div class="book-meta-box">
                                <strong>Autoria:</strong> {item.get('autor') or 'Não informada'}<br>
                                <strong>Publicação:</strong> {item.get('editora') or 'Editora não informada'} ({item.get('ano') or 's.d.'}) &nbsp;|&nbsp;
                                <strong>ISBN:</strong> {item.get('isbn') or 'N/A'}<br>
                                <strong>Disponibilidade:</strong> {item.get('exemplares') or '0'} exemplar(es) físico(s) &nbsp;|&nbsp;
                                <strong>Chamada / Local:</strong> {item.get('localizacao') or 'Não informada'}
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )
                        discs = mapa_obra_disciplinas.get(item["normalizado"])
                        if discs:
                            st.success(f"📌 Consta no PPC nas disciplinas: {', '.join(sorted(discs))}")
                        if item.get("abnt"):
                            with st.expander("Visualizar referência catalográfica"):
                                st.text(re.sub(r"<[^>]+>", " ", item["abnt"]))
                    with c_capa:
                        if item.get("capa", "").startswith("http"):
                            st.image(item["capa"], width=95)
                        st.caption(f"Afinidade: {item['relevancia']:.0f}%")
        else:
            with st.container(border=True):
                st.markdown("#### 👋 Bem-vindo à Consulta Bibliográfica")
                st.write(
                    "Utilize o painel ao lado para localizar livros por **iniciais** (ex.: *calc*, *fis*, *hib*), "
                    "digitar termos **sem acentuação** ou filtrar diretamente pela **matéria** desejada."
                )

# --------------------------- SEÇÃO 2: AUDITORIA ---------------------------
elif secao_ativa == "📋 Auditoria de Ementário (PPC)":
    st.markdown("### 📋 Auditoria Automatizada de Projeto Pedagógico (PDF)")
    st.write(
        "Submeta o arquivo PDF do ementário. O cruzamento com o acervo será iniciado imediatamente após o envio."
    )

    arquivo_pdf = st.file_uploader(
        "Selecione o ementário do curso em formato PDF",
        type=["pdf"],
        key="ementario_pdf",
    )

    if arquivo_pdf is not None:
        pdf_bytes = arquivo_pdf.getvalue()
        assinatura_atual = (arquivo_pdf.name, len(pdf_bytes))

        if st.session_state.get("assinatura_pdf") != assinatura_atual:
            try:
                with st.spinner("Processando ementário e cruzando referências com o catálogo..."):
                    df, _, disciplinas, _ = processar_cache(
                        pdf_bytes, st.session_state["acervo_bytes"]
                    )
                st.session_state["resultado_ementario"] = (df, disciplinas, arquivo_pdf.name)
                st.session_state["assinatura_pdf"] = assinatura_atual
                st.session_state["mostrar_detalhes_auditoria"] = False
            except Exception as erro:
                st.error(f"Erro ao processar o PDF: {erro}")

    if "resultado_ementario" in st.session_state:
        df, disciplinas, nome_pdf = st.session_state["resultado_ementario"]

        if df.empty:
            st.warning(
                "Não foram identificadas referências bibliográficas no PDF enviado. "
                "Certifique-se de que o arquivo possui texto selecionável e as seções 'Bibliografia Básica' e 'Bibliografia Complementar'."
            )
        else:
            colunas = [
                "Disciplina",
                "Tipo de Bibliografia",
                "Referência Extraída",
                "Formato Válido?",
                "Presente no Acervo?",
                "Obra no Acervo",
                "Tipo de Acervo",
                "Exemplares Físicos (Qtd)",
                "Similaridade",
                "Detalhe Validação",
            ]
            csv_bytes = df[colunas].to_csv(
                index=False, sep=";", encoding="utf-8-sig"
            ).encode("utf-8-sig")
            pdf_relatorio_bytes = relatorio_pdf(df, nome_pdf)

            st.markdown(
                f"""
                <div class="download-card">
                    <h4>✅ Processamento finalizado: {nome_pdf}</h4>
                    <p>Deseja baixar o relatório gerencial consolidado antes de visualizar os resultados na tela?</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            col_d1, col_d2, col_d3 = st.columns(3)
            with col_d1:
                st.download_button(
                    "📥 Baixar Relatório Oficial (PDF)",
                    pdf_relatorio_bytes,
                    file_name="relatorio_auditoria_ppc.pdf",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                )
            with col_d2:
                st.download_button(
                    "📊 Baixar Planilha de Dados (CSV)",
                    csv_bytes,
                    file_name="auditoria_bibliografica_ppc.csv",
                    mime="text/csv",
                    use_container_width=True,
                )
            with col_d3:
                if not st.session_state.get("mostrar_detalhes_auditoria", False):
                    if st.button("👁️ Visualizar Resultados na Tela", use_container_width=True):
                        st.session_state["mostrar_detalhes_auditoria"] = True
                        st.rerun()
                else:
                    if st.button("🙈 Recolher Resultados da Tela", use_container_width=True):
                        st.session_state["mostrar_detalhes_auditoria"] = False
                        st.rerun()

            if st.session_state.get("mostrar_detalhes_auditoria", False):
                st.markdown("---")
                total_refs = len(df)
                presentes = int((df["Presente no Acervo?"] == "Sim").sum())
                ausentes = int((df["Presente no Acervo?"] == "Não").sum())
                cobertura = (presentes / total_refs * 100) if total_refs else 0.0

                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("Disciplinas", len(disciplinas))
                m2.metric("Referências", total_refs)
                m3.metric("Atendidas no Acervo", presentes)
                m4.metric("Ausentes no Acervo", ausentes)
                m5.metric("Índice de Cobertura", f"{cobertura:.1f}%")

                tab_disc, tab_planilha = st.tabs(
                    ["📑 Análise por Componente Curricular", "📋 Tabela Geral Auditada"]
                )

                with tab_disc:
                    f_col1, f_col2 = st.columns(2)
                    with f_col1:
                        filtro_disc = st.selectbox(
                            "Filtrar Componente Curricular",
                            ["Todas"] + sorted(df["Disciplina"].dropna().unique().tolist()),
                            key="filtro_disc_ementario",
                        )
                    with f_col2:
                        filtro_status = st.selectbox(
                            "Situação no Acervo",
                            ["Todas", "Apenas não localizadas", "Apenas com formato pendente"],
                            key="filtro_status_ementario",
                        )

                    vis = df.copy()
                    if filtro_disc != "Todas":
                        vis = vis[vis["Disciplina"] == filtro_disc]
                    if filtro_status == "Apenas não localizadas":
                        vis = vis[vis["Presente no Acervo?"] == "Não"]
                    elif filtro_status == "Apenas com formato pendente":
                        vis = vis[vis["Formato Válido?"] == "Não"]

                    if vis.empty:
                        st.info("Nenhum registro encontrado para os filtros aplicados.")
                    else:
                        expandir_padrao = (filtro_disc != "Todas") or (filtro_status != "Todas")
                        for disciplina, grupo in vis.groupby("Disciplina", sort=True):
                            with st.expander(
                                f"📘 {disciplina} ({len(grupo)} obra(s))", expanded=expandir_padrao
                            ):
                                for tipo in ["Básica", "Complementar"]:
                                    sub = grupo[grupo["Tipo de Bibliografia"] == tipo]
                                    st.markdown(f"**Bibliografia {tipo}**")
                                    if sub.empty:
                                        st.caption("Sem registros nesta categoria.")
                                        continue
                                    for _, linha in sub.iterrows():
                                        presente = linha["Presente no Acervo?"] == "Sim"
                                        marcador = "✅" if presente else "⚠️"
                                        st.markdown(f"{marcador} **{linha['Referência Extraída']}**")
                                        if presente:
                                            st.caption(
                                                f"Localizado: {linha['Obra no Acervo']} | "
                                                f"Modalidade: {linha['Tipo de Acervo']} | "
                                                f"Exemplares: {linha['Exemplares Físicos (Qtd)']} | "
                                                f"Similaridade: {linha['Similaridade']}%"
                                            )
                                        else:
                                            st.caption(
                                                f"Não localizado no catálogo (maior similaridade: "
                                                f"{linha['Similaridade']}%)."
                                            )

                with tab_planilha:
                    st.dataframe(df[colunas], use_container_width=True, hide_index=True)

# --------------------------- SEÇÃO 3: CATÁLOGO ----------------------------
elif secao_ativa == "🗂️ Catálogo Geral":
    st.markdown("### 🗂️ Listagem Geral do Acervo Institucional")
    c_cat1, c_cat2 = st.columns([2, 1])
    with c_cat1:
        busca_tabela = st.text_input(
            "Filtrar catálogo (iniciais, título, autor ou ISBN — sem acentos)",
            key="filtro_acervo",
            placeholder="Digite para filtrar instantaneamente...",
        )
    with c_cat2:
        tipo_tabela = st.multiselect(
            "Modalidade",
            ["Físico", "Virtual"],
            default=["Físico", "Virtual"],
            key="tipos_acervo",
        )

    lista = []
    q_tabela = normalizar(busca_tabela)
    for item in metadados:
        if item.get("tipo") not in tipo_tabela:
            continue
        if q_tabela and q_tabela not in normalizar(
            " ".join(
                [
                    item.get("titulo", ""),
                    item.get("subtitulo", ""),
                    item.get("autor", ""),
                    item.get("isbn", ""),
                ]
            )
        ):
            continue
        lista.append(item)

    st.caption(f"Exibindo {len(lista):,} de {len(metadados):,} títulos registrados.")
    if lista:
        df_acervo = pd.DataFrame(
            [
                {
                    "Título": x["titulo"],
                    "Autor(es)": x["autor"],
                    "Modalidade": x["tipo"],
                    "Editora": x["editora"],
                    "Ano": x["ano"],
                    "ISBN": x["isbn"],
                    "Exemplares": x["exemplares"],
                    "Localização": x["localizacao"],
                }
                for x in lista
            ]
        )
        st.dataframe(df_acervo, use_container_width=True, hide_index=True)
        st.download_button(
            "📥 Exportar Listagem Filtrada (CSV)",
            df_acervo.to_csv(index=False, sep=";", encoding="utf-8-sig").encode("utf-8-sig"),
            file_name="catalogo_institucional.csv",
            mime="text/csv",
        )
    else:
        st.info("Nenhuma obra corresponde aos filtros aplicados.")

st.markdown("---")
st.caption(
    "Sistema Integrado de Bibliotecas Universitárias • Correspondência textual aproximada com normalização sem acentuação."
)
