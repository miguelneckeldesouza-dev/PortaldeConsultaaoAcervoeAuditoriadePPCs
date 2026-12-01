# -*- coding: utf-8 -*-
"""
Sistema de Biblioteca e Auditoria Bibliográfica de PPCs
Aplicação web Streamlit para biblioteca universitária:
Pesquisa no acervo + leitura de ementário (PDF) + acervo (JSON) -> CSV e PDF.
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
    page_title="Biblioteca Universitária | Auditoria Bibliográfica",
    page_icon="📘",
    layout="wide",
)

# --------------------------- Tema Visual Azul ---------------------------
st.markdown(
    """
    <style>
        .stApp {
            background: linear-gradient(180deg, #f4f8fc 0%, #ffffff 260px);
        }
        [data-testid="stSidebar"] {
            background-color: #eef4fb;
            border-right: 1px solid #d4e3f5;
        }
        .bib-header {
            background: linear-gradient(135deg, #0f2c59 0%, #1d5fa7 65%, #2b7de9 100%);
            color: #ffffff;
            padding: 1.35rem 1.6rem;
            border-radius: 12px;
            margin-bottom: 1.1rem;
            box-shadow: 0 4px 14px rgba(15, 44, 89, 0.12);
        }
        .bib-header h1 {
            color: #ffffff !important;
            font-size: 1.75rem;
            margin: 0 0 0.35rem 0;
            font-weight: 700;
        }
        .bib-header p {
            color: #e3efff;
            margin: 0;
            font-size: 0.98rem;
        }
        .download-prompt {
            background-color: #ebf3fc;
            border-left: 5px solid #155799;
            padding: 1rem 1.25rem;
            border-radius: 8px;
            margin: 1rem 0;
        }
        .bib-badge {
            display: inline-block;
            padding: 0.18rem 0.6rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            margin-right: 0.35rem;
        }
        .badge-fisico {
            background-color: #dbeafe;
            color: #1e40af;
            border: 1px solid #93c5fd;
        }
        .badge-virtual {
            background-color: #e0f2fe;
            color: #075985;
            border: 1px solid #7dd3fc;
        }
        .badge-ambos {
            background-color: #e8eefc;
            color: #1d3a8a;
            border: 1px solid #a5b8f0;
        }
        .stButton > button[kind="primary"] {
            background-color: #155799;
            border-color: #155799;
            color: #ffffff;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: #0f3f73;
            border-color: #0f3f73;
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.5rem;
        }
        .stTabs [data-baseweb="tab"] {
            background-color: #eef4fb;
            border-radius: 8px 8px 0 0;
            padding: 0.55rem 1rem;
            color: #1e3a5f;
            font-weight: 600;
        }
        .stTabs [aria-selected="true"] {
            background-color: #155799 !important;
            color: #ffffff !important;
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
    linha = linha.replace("\x00", " ")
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
    azul_escuro = colors.HexColor("#0F2C59")
    azul_medio = colors.HexColor("#1D5FA7")
    azul_claro = colors.HexColor("#EBF3FC")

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
            textColor=azul_escuro,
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
        Paragraph("Relatório Gerencial de Análise Bibliográfica — Biblioteca", styles["TituloCentro"]),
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
                ("BACKGROUND", (0, 0), (-1, 0), azul_escuro),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, azul_claro]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BFD3EA")),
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
                ("BACKGROUND", (0, 0), (-1, 0), azul_escuro),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, azul_claro]),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#BFD3EA")),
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
                        ("BACKGROUND", (0, 0), (-1, 0), azul_medio),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, azul_claro]),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#BFD3EA")),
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
        return '<span class="bib-badge badge-ambos">Físico + Virtual</span>'
    if "físico" in t:
        return '<span class="bib-badge badge-fisico">Acervo Físico</span>'
    if "virtual" in t:
        return '<span class="bib-badge badge-virtual">Acervo Virtual</span>'
    return ""


# --------------------------- Interface ------------------------------------
st.markdown(
    """
    <div class="bib-header">
        <h1>📘 Biblioteca Universitária — Consulta e Auditoria de PPCs</h1>
        <p>Consulte o acervo institucional e audite ementários (PDF) cruzando bibliografia básica e complementar com o catálogo.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# 1. Carregamento automático ou invisível após upload do Acervo JSON
if "acervo_bytes" not in st.session_state:
    if os.path.exists("acervo.json"):
        with open("acervo.json", "rb") as f:
            st.session_state["acervo_bytes"] = f.read()
            st.session_state["acervo_nome"] = "acervo.json (base padrão)"

if "acervo_bytes" not in st.session_state:
    st.markdown("### 📂 Configuração Inicial da Base")
    st.info("Selecione o arquivo JSON do acervo universitário uma única vez para liberar o sistema.")
    upload_inicial = st.file_uploader(
        "Carregar base do acervo (JSON)",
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

# Barra lateral limpa (uploader fica invisível após o carregamento)
total_fisicos_base = sum(
    extrair_inteiro(x.get("exemplares")) for x in metadados if x.get("tipo") == "Físico"
)
st.sidebar.header("📘 Base da Biblioteca")
st.sidebar.success(f"Acervo ativo ({len(metadados):,} títulos)")
st.sidebar.metric("Títulos indexados", f"{len(metadados):,}")
st.sidebar.metric("Exemplares físicos (base)", f"{total_fisicos_base:,}")
if st.sidebar.button("🔄 Trocar base do acervo (JSON)", use_container_width=True):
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

aba_busca, aba_ementario, aba_acervo = st.tabs(
    ["🔎 Pesquisar no acervo", "📄 Auditar ementário (PPC)", "📚 Explorar catálogo"]
)

# --------------------------- ABA 1: PESQUISA ------------------------------
with aba_busca:
    st.subheader("Pesquisa livre no acervo universitário")
    st.write(
        "Pesquise por **iniciais**, **sem acentuação** ou selecione a **matéria** (ex.: Cálculo, Resistência dos Materiais, Física)."
    )

    c_busca1, c_busca2 = st.columns([2, 1])
    with c_busca1:
        termo = st.text_input(
            "Buscar por iniciais, título, autor ou ISBN",
            placeholder="Ex.: calc, resis, hib, stuart, 978...",
        )
    with c_busca2:
        materia_selecionada = st.selectbox(
            "Filtrar por matéria / área",
            list(MATERIAS_PALAVRAS_CHAVE.keys()),
        )

    f1, f2, f3, f4 = st.columns(4)
    with f1:
        tipo_busca = st.selectbox("Tipo de material", ["Todos", "Físico", "Virtual"])
    with f2:
        apenas_disponiveis = st.checkbox("Apenas com exemplares físicos (> 0)", value=False)
    with f3:
        limite = st.selectbox("Quantidade de resultados", [10, 20, 50, 100], index=1)
    with f4:
        ordenar = st.selectbox("Ordenar por", ["Relevância", "Título", "Ano (mais recente)"])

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

            # Filtro por matéria
            if palavras_materia:
                if not any(kw in texto_completo for kw in palavras_materia):
                    continue

            score = 0.0
            if q:
                # Verifica correspondência por iniciais (início do título, início de qualquer palavra ou autor)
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
                # Apenas filtro de matéria ativo
                score = 100.0 if any(kw in tit_norm for kw in palavras_materia) else 85.0

            resultados_busca.append({**item, "relevancia": round(score, 1)})

        if ordenar == "Título":
            resultados_busca.sort(key=lambda x: x["normalizado"])
        elif ordenar == "Ano (mais recente)":
            resultados_busca.sort(
                key=lambda x: (x.get("ano", ""), x["normalizado"]), reverse=True
            )
        else:
            resultados_busca.sort(key=lambda x: (-x["relevancia"], x["normalizado"]))

        resultados_busca = resultados_busca[:limite]
        st.write(f"**{len(resultados_busca)} resultado(s) encontrado(s)**")
        if not resultados_busca:
            st.warning("Nenhuma obra encontrada com os filtros atuais. Tente outras iniciais ou matéria.")

        for n, item in enumerate(resultados_busca, start=1):
            with st.container(border=True):
                c_img, c_info = st.columns([1, 5])
                with c_img:
                    if item.get("capa", "").startswith("http"):
                        st.image(item["capa"], width=105)
                with c_info:
                    st.markdown(
                        f"**{n}. {item['titulo']}** {render_badge_tipo(item.get('tipo'))}",
                        unsafe_allow_html=True,
                    )
                    if item.get("subtitulo"):
                        st.caption(item["subtitulo"])
                    st.write(f"**Autor(es):** {item.get('autor') or 'Não informado'}")
                    st.write(
                        f"**Editora:** {item.get('editora') or 'Não informada'}  |  "
                        f"**Ano:** {item.get('ano') or 'Não informado'}  |  "
                        f"**ISBN:** {item.get('isbn') or 'Não informado'}"
                    )
                    st.write(
                        f"**Exemplares físicos:** {item.get('exemplares') or '0'}  |  "
                        f"**Localização:** {item.get('localizacao') or 'Não informada'}"
                    )
                    discs = mapa_obra_disciplinas.get(item["normalizado"])
                    if discs:
                        st.info(f"📚 Disciplinas vinculadas no PPC: {', '.join(sorted(discs))}")
                    if item.get("abnt"):
                        with st.expander("Referência bibliográfica"):
                            st.text(re.sub(r"<[^>]+>", " ", item["abnt"]))
                    st.caption(f"Relevância da busca: {item['relevancia']:.0f}%")

# --------------------------- ABA 2: AUDITORIA -----------------------------
with aba_ementario:
    st.subheader("Auditoria automática de ementário (PDF)")
    st.write(
        "Envie o PDF do ementário. A auditoria será executada imediatamente ao carregar o arquivo."
    )
    arquivo_pdf = st.file_uploader(
        "Ementário do curso (PDF)", type=["pdf"], key="ementario_pdf"
    )

    if arquivo_pdf is not None:
        pdf_bytes = arquivo_pdf.getvalue()
        assinatura_atual = (arquivo_pdf.name, len(pdf_bytes))

        # Executa automaticamente assim que o arquivo é enviado ou alterado
        if st.session_state.get("assinatura_pdf") != assinatura_atual:
            try:
                with st.spinner("Auditando ementário automaticamente..."):
                    df, _, disciplinas, _ = processar_cache(
                        pdf_bytes, st.session_state["acervo_bytes"]
                    )
                st.session_state["resultado_ementario"] = (df, disciplinas, arquivo_pdf.name)
                st.session_state["assinatura_pdf"] = assinatura_atual
                st.session_state["mostrar_detalhes_auditoria"] = False
            except Exception as erro:
                st.error(f"Não foi possível analisar o ementário: {erro}")

    if "resultado_ementario" in st.session_state:
        df, disciplinas, nome_pdf = st.session_state["resultado_ementario"]

        if df.empty:
            st.warning(
                "Nenhuma referência bibliográfica foi extraída. Verifique se o PDF possui "
                "texto selecionável e se contém 'Bibliografia Básica' e 'Bibliografia Complementar'."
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

            # Pergunta ao auditor se deseja baixar o relatório ANTES de mostrar o resultado
            st.markdown(
                f"""
                <div class="download-prompt">
                    <strong>✅ Auditoria concluída para "{nome_pdf}"!</strong><br>
                    Deseja baixar o relatório gerencial antes de visualizar os resultados detalhados na tela?
                </div>
                """,
                unsafe_allow_html=True,
            )

            b1, b2, b3 = st.columns(3)
            with b1:
                st.download_button(
                    "⬇️ Sim, baixar Relatório PDF",
                    pdf_relatorio_bytes,
                    file_name="relatorio_auditoria_biblioteca.pdf",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                )
            with b2:
                st.download_button(
                    "⬇️ Sim, baixar Planilha CSV",
                    csv_bytes,
                    file_name="auditoria_ementario_acervo.csv",
                    mime="text/csv",
                    use_container_width=True,
                )
            with b3:
                if not st.session_state.get("mostrar_detalhes_auditoria", False):
                    if st.button("👁️ Mostrar resultado na tela agora", use_container_width=True):
                        st.session_state["mostrar_detalhes_auditoria"] = True
                        st.rerun()
                else:
                    if st.button("🙈 Ocultar resultado detalhado", use_container_width=True):
                        st.session_state["mostrar_detalhes_auditoria"] = False
                        st.rerun()

            # Exibe os resultados na tela apenas após confirmação do auditor
            if st.session_state.get("mostrar_detalhes_auditoria", False):
                st.markdown("---")
                total_refs = len(df)
                presentes = int((df["Presente no Acervo?"] == "Sim").sum())
                ausentes = int((df["Presente no Acervo?"] == "Não").sum())
                cobertura = (presentes / total_refs * 100) if total_refs else 0.0

                a, b, c, d, e = st.columns(5)
                a.metric("Disciplinas", len(disciplinas))
                b.metric("Referências", total_refs)
                c.metric("No acervo", presentes)
                d.metric("Não localizadas", ausentes)
                e.metric("Cobertura", f"{cobertura:.1f}%")

                st.markdown("#### Detalhamento por disciplina")
                f_col1, f_col2 = st.columns(2)
                with f_col1:
                    filtro_disc = st.selectbox(
                        "Disciplina",
                        ["Todas"] + sorted(df["Disciplina"].dropna().unique().tolist()),
                        key="filtro_disc_ementario",
                    )
                with f_col2:
                    filtro_status = st.selectbox(
                        "Status da referência",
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
                    st.info("Nenhuma referência corresponde aos filtros selecionados.")
                else:
                    expandir_padrao = (filtro_disc != "Todas") or (filtro_status != "Todas")
                    for disciplina, grupo in vis.groupby("Disciplina", sort=True):
                        with st.expander(
                            f"{disciplina} — {len(grupo)} referência(s)", expanded=expandir_padrao
                        ):
                            for tipo in ["Básica", "Complementar"]:
                                sub = grupo[grupo["Tipo de Bibliografia"] == tipo]
                                st.markdown(f"**Bibliografia {tipo.lower()}**")
                                if sub.empty:
                                    st.caption("Nenhuma referência nesta categoria para o filtro atual.")
                                    continue
                                for _, linha in sub.iterrows():
                                    presente = linha["Presente no Acervo?"] == "Sim"
                                    icone = "🔵" if presente else "🟠"
                                    st.markdown(f"{icone} **{linha['Referência Extraída']}**")
                                    if presente:
                                        st.caption(
                                            f"No acervo: {linha['Obra no Acervo']} | "
                                            f"{linha['Tipo de Acervo']} | "
                                            f"Exemplares físicos: {linha['Exemplares Físicos (Qtd)']} | "
                                            f"Similaridade: {linha['Similaridade']}%"
                                        )
                                    else:
                                        st.caption(
                                            f"Não localizada automaticamente (maior similaridade: "
                                            f"{linha['Similaridade']}%). Recomenda-se conferência ou aquisição."
                                        )

                st.markdown("#### Tabela completa de auditoria")
                st.dataframe(df[colunas], use_container_width=True, hide_index=True)

# --------------------------- ABA 3: CATÁLOGO ------------------------------
with aba_acervo:
    st.subheader("Explorar catálogo completo")
    st.write("Consulte e exporte os títulos carregados do JSON do acervo.")
    busca_tabela = st.text_input(
        "Filtrar por iniciais, título, autor ou ISBN (sem necessidade de acentos)",
        key="filtro_acervo",
        placeholder="Digite iniciais ou parte do título, autor ou ISBN",
    )
    tipo_tabela = st.multiselect(
        "Tipos de acervo",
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

    st.caption(f"{len(lista):,} obra(s) exibida(s) de {len(metadados):,} no acervo.")
    if lista:
        df_acervo = pd.DataFrame(
            [
                {
                    "Título": x["titulo"],
                    "Autor(es)": x["autor"],
                    "Tipo": x["tipo"],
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
            "⬇️ Exportar catálogo filtrado (CSV)",
            df_acervo.to_csv(index=False, sep=";", encoding="utf-8-sig").encode("utf-8-sig"),
            file_name="catalogo_biblioteca.csv",
            mime="text/csv",
        )
    else:
        st.info("Nenhuma obra corresponde aos filtros selecionados.")

st.divider()
st.caption(
    "A busca utiliza correspondência textual aproximada e normalização sem acentos. "
    "No cruzamento com ementários, a similaridade é indicativa e deve ser conferida pela equipe da biblioteca."
)
