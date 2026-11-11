# -*- coding: utf-8 -*-
"""
Sistema de Auditoria e Análise de Bibliografia de PPCs
Aplicação web Streamlit: PDF do ementário + JSON do acervo -> CSV e PDF.
"""
import io, json, re, unicodedata
from collections import defaultdict, Counter
from difflib import SequenceMatcher

import pandas as pd
import pdfplumber
import streamlit as st
from rapidfuzz import fuzz, process
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak,
    KeepTogether
)

st.set_page_config(page_title="Auditoria Bibliográfica de PPCs", page_icon="📚",
                   layout="wide")

# --------------------------- Normalização ---------------------------------
def sem_acento(valor):
    valor = str(valor or "")
    return "".join(c for c in unicodedata.normalize("NFKD", valor)
                   if not unicodedata.combining(c))

def normalizar(valor):
    valor = sem_acento(valor).upper()
    valor = re.sub(r"[^A-Z0-9]+", " ", valor)
    return re.sub(r"\s+", " ", valor).strip()

def normalizar_isbn(valor):
    return re.sub(r"[^0-9Xx]", "", str(valor or "")).upper()

def limpar_linha(linha):
    linha = linha.replace("\x00", " ")
    linha = re.sub(r"\s+", " ", linha).strip()
    return linha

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

    # Uma referência nova costuma começar por sobrenome em caixa alta seguido de vírgula.
    inicio_autor = re.compile(r"^(?:[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ][A-ZÁÉÍÓÚÂÊÔÃÕÇÜ'’-]+|[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ])\s*,")
    for linha in linhas:
        if re.match(r"^(UNIVERSIDADE FEDERAL|PRÓ.REITORIA|DIRETORIA DE ENSINO|APÊNDICE|Componente Curricular)", linha, re.I):
            continue
        if inicio_autor.match(linha) and atual:
            texto_atual = " ".join(atual).strip()
            # Não separar continuação iniciada por autor em caixa alta após quebra de linha.
            if re.search(r"ISBN\s*[:.]?\s*[\dXx-]{8,}", texto_atual, re.I) or \
               (re.search(r"\b(?:19|20)\d{2}\b", texto_atual) and texto_atual.rstrip().endswith(".")):
                referencias.append(texto_atual)
                atual = []
        atual.append(linha)
        if re.search(r"\bISBN\s*[:.]?\s*[0-9Xx][0-9Xx\- ]{8,}", " ".join(atual), re.I):
            referencias.append(" ".join(atual).strip())
            atual = []
    if atual:
        referencias.append(" ".join(atual).strip())

    # Remove fragmentos curtos e duplicatas literais consecutivas.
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
                registros.append({
                    "Disciplina": disciplina_atual,
                    "Tipo de Bibliografia": tipo_atual,
                    "Referência Extraída": ref
                })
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
            # O nome da disciplina aparece nas próximas linhas não vazias.
            j = i + 1
            while j < len(linhas):
                candidato = limpar_linha(linhas[j])
                if candidato and not re.search(
                    r"^(UNIVERSIDADE|PRÓ.REITORIA|DIRETORIA|Unidade Acadêmica|Carga Horária)$",
                    candidato, re.I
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

        # Interrompe o bloco ao encontrar início de outra disciplina.
        if tipo_atual and re.search(r"Componente Curricular", linha, re.I):
            finalizar_bloco()
            tipo_atual = None
        elif tipo_atual:
            bloco.append(linha)
        i += 1

    finalizar_bloco()
    return registros, sorted(set(disciplinas)), texto

# --------------------------- Acervo ---------------------------------------
def carregar_acervo(json_bytes):
    dados = json.loads(json_bytes.decode("utf-8-sig"))
    if isinstance(dados, dict):
        # Aceita JSON cujo conteúdo esteja dentro de uma chave.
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
    # Remove autores iniciais; o primeiro ponto geralmente encerra a autoria.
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
        "local_editora": bool(re.search(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇÜ][^.;:]{1,50}:\s*[^,.;]{2,}", ref)),
        "ano": bool(re.search(r"\b(?:19|20)\d{2}\b", ref)),
        "isbn_opcional": True
    }
    return all(checks.values()), checks

def preparar_acervo(obras):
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
            "autor": campo(obra, "AUTOR (A)", "AUTOR", "autor"),
            "tipo": "Físico" if "FISICO" in tipo else ("Virtual" if "VIRTUAL" in tipo else tipo.title()),
            "exemplares": campo(obra, "EXEMPLARES", "exemplares"),
            "isbn": isbn,
            "editora": campo(obra, "EDITORA/SELO", "EDITORA", "editora"),
            "ano": campo(obra, "ANO DE PUBLICAÇÃO", "ANO", "ano"),
            "normalizado": tit_norm
        }
        metadados.append(item)
        titulos.append(tit_norm)
        if isbn:
            indice_isbn[isbn].append(item)
    return indice_isbn, titulos, metadados

def cruzar_com_acervo(ref, indice_isbn, titulos, metadados):
    isbns = re.findall(r"\bISBN\s*[:.]?\s*([0-9Xx][0-9Xx\- ]{8,})", ref, re.I)
    for isbn_raw in isbns:
        isbn = normalizar_isbn(isbn_raw)
        if isbn in indice_isbn:
            achados = indice_isbn[isbn]
            return consolidar_achados(achados, "ISBN")

    titulo = titulo_da_referencia(ref)
    alvo = normalizar(titulo)
    if not alvo:
        alvo = normalizar(ref)
    if not titulos:
        return None, 0
    resultado = process.extractOne(alvo, titulos, scorer=fuzz.token_set_ratio)
    if resultado:
        _, nota, pos = resultado
        if nota >= 86:
            return metadados[pos], nota
    return None, resultado[1] if resultado else 0

def consolidar_achados(achados, criterio):
    # Se houver exemplar físico e e-book para a mesma obra, mostra ambos.
    tipos = sorted(set(x["tipo"] for x in achados))
    total = sum(int(re.sub(r"\D", "", x["exemplares"]) or 0)
                for x in achados if x["tipo"] == "Físico")
    principal = dict(achados[0])
    principal["tipo"] = " + ".join(tipos)
    principal["exemplares"] = str(total)
    principal["criterio"] = criterio
    return principal, 100

# --------------------------- Processamento --------------------------------
def processar(pdf_bytes, json_bytes):
    registros, disciplinas, texto_pdf = extrair_bibliografia(pdf_bytes)
    obras = carregar_acervo(json_bytes)
    indice_isbn, titulos, metadados = preparar_acervo(obras)

    resultados = []
    for reg in registros:
        ref = reg["Referência Extraída"]
        valido, checks = validar_formato(ref)
        obra, score = cruzar_com_acervo(ref, indice_isbn, titulos, metadados)
        resultados.append({
            **reg,
            "Formato Válido?": "Sim" if valido else "Não",
            "Presente no Acervo?": "Sim" if obra else "Não",
            "Tipo de Acervo": obra["tipo"] if obra else "Inexistente",
            "Exemplares Físicos (Qtd)": obra["exemplares"] if obra and obra["tipo"] in ("Físico", "Físico + Virtual", "Virtual + Físico") else ("0" if not obra else obra["exemplares"]),
            "Obra no Acervo": obra["titulo"] if obra else "",
            "Similaridade": round(score, 1),
            "Detalhe Validação": ", ".join(k for k,v in checks.items() if not v and k != "isbn_opcional")
        })
    return pd.DataFrame(resultados), obras, disciplinas, texto_pdf

def relatorio_pdf(df, nome_curso="Ementário analisado"):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4),
        rightMargin=1.2*cm, leftMargin=1.2*cm, topMargin=1.2*cm, bottomMargin=1.2*cm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="TituloCentro", parent=styles["Title"],
                              alignment=TA_CENTER, fontSize=16, leading=20))
    styles.add(ParagraphStyle(name="Pequeno", parent=styles["BodyText"],
                              fontSize=7, leading=9, wordWrap="CJK"))
    story = [Paragraph("Relatório Gerencial de Análise Bibliográfica", styles["TituloCentro"]),
             Paragraph(nome_curso, styles["Heading2"]), Spacer(1, 8)]
    if df.empty:
        story.append(Paragraph("Nenhuma referência bibliográfica foi extraída do PDF.", styles["BodyText"]))
        doc.build(story)
        return buffer.getvalue()

    total = len(df)
    resumo = [
        ["Indicador", "Quantidade"],
        ["Referências extraídas", total],
        ["Referências presentes no acervo", int((df["Presente no Acervo?"]=="Sim").sum())],
        ["Referências ausentes", int((df["Presente no Acervo?"]=="Não").sum())],
        ["Referências com formato válido", int((df["Formato Válido?"]=="Sim").sum())],
        ["Referências com formatação pendente", int((df["Formato Válido?"]=="Não").sum())],
        ["Disciplinas identificadas", df["Disciplina"].nunique()]
    ]
    t = Table(resumo, colWidths=[8*cm, 4*cm])
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#243B53")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.4,colors.grey),
        ("PADDING",(0,0),(-1,-1),5)]))
    story += [t, Spacer(1,12), Paragraph("Frequência de citação por obra", styles["Heading2"])]

    freq = df.assign(_obra=df["Obra no Acervo"].where(df["Obra no Acervo"]!="", df["Referência Extraída"].str.slice(0,100)))
    agrupado = freq.groupby("_obra").agg(
        Disciplinas=("Disciplina","nunique"),
        Basica=("Tipo de Bibliografia",lambda x:(x=="Básica").sum()),
        Complementar=("Tipo de Bibliografia",lambda x:(x=="Complementar").sum()),
        Fisicos=("Exemplares Físicos (Qtd)",lambda x: max([int(re.sub(r"\D","",str(v)) or 0) for v in x], default=0))
    ).reset_index().sort_values(["Disciplinas","Basica","Complementar"],ascending=False)
    dados = [["Obra", "Disciplinas", "Básica", "Complementar", "Exemplares físicos"]]
    for _,r in agrupado.iterrows():
        dados.append([Paragraph(str(r["_obra"])[:115],styles["Pequeno"]), str(r["Disciplinas"]),
                      str(r["Basica"]),str(r["Complementar"]),str(r["Fisicos"])])
    tab = Table(dados, repeatRows=1, colWidths=[15*cm,2.2*cm,2*cm,2.5*cm,3*cm])
    tab.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#243B53")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),
        ("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),7),("PADDING",(0,0),(-1,-1),4)]))
    story += [tab, PageBreak(), Paragraph("Inconsistências e pendências", styles["Heading2"])]

    for titulo, filtro in [
        ("Obras/disciplinas ausentes do acervo", df["Presente no Acervo?"]=="Não"),
        ("Referências com formatação pendente", df["Formato Válido?"]=="Não")
    ]:
        story.append(Paragraph(titulo, styles["Heading3"]))
        subset = df[filtro]
        if subset.empty:
            story.append(Paragraph("Nenhuma pendência identificada.", styles["BodyText"]))
        else:
            rows = [["Disciplina","Bibliografia","Referência"]]
            for _,r in subset.iterrows():
                rows.append([Paragraph(str(r["Disciplina"]),styles["Pequeno"]),
                             str(r["Tipo de Bibliografia"]),
                             Paragraph(str(r["Referência Extraída"])[:450],styles["Pequeno"])])
            tt=Table(rows,repeatRows=1,colWidths=[5*cm,3*cm,17*cm])
            tt.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#526D82")),
                ("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),
                ("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),7),("PADDING",(0,0),(-1,-1),4)]))
            story += [tt, Spacer(1,10)]
    doc.build(story)
    return buffer.getvalue()

# --------------------------- Interface ------------------------------------
st.title("📚 Sistema de Auditoria e Análise de Bibliografia de PPCs")
st.write("Envie o ementário em PDF e a base do acervo em JSON para validar referências, cruzar obras e gerar relatórios.")

c1,c2=st.columns(2)
with c1:
    arquivo_pdf=st.file_uploader("1. Ementário do curso (PDF)",type=["pdf"])
with c2:
    arquivo_json=st.file_uploader("2. Base de dados do acervo (JSON)",type=["json"])

if st.button("Processar arquivos",type="primary",disabled=not (arquivo_pdf and arquivo_json)):
    try:
        with st.spinner("Extraindo referências e cruzando com o acervo. Em uma base grande, isso pode levar alguns instantes..."):
            df, obras, disciplinas, texto = processar(arquivo_pdf.getvalue(),arquivo_json.getvalue())
        st.session_state["resultado"]=(df,obras,disciplinas)
        st.success(f"Processamento concluído: {len(df)} referências extraídas.")
    except Exception as erro:
        st.error(f"Não foi possível processar os arquivos: {erro}")

if "resultado" in st.session_state:
    df,obras,disciplinas=st.session_state["resultado"]
    st.subheader("Painel de resultados")
    k1,k2,k3,k4=st.columns(4)
    k1.metric("Referências",len(df))
    k2.metric("No acervo",int((df["Presente no Acervo?"]=="Sim").sum()) if not df.empty else 0)
    k3.metric("Ausentes",int((df["Presente no Acervo?"]=="Não").sum()) if not df.empty else 0)
    k4.metric("Formatação pendente",int((df["Formato Válido?"]=="Não").sum()) if not df.empty else 0)

    if df.empty:
        st.warning("Nenhuma referência foi identificada. Verifique se o PDF contém texto selecionável.")
    else:
        st.caption(f"{len(disciplinas)} disciplinas identificadas | {len(obras):,} registros no acervo")
        f1,f2=st.columns(2)
        with f1:
            opcoes=["Todas"]+sorted(df["Disciplina"].dropna().unique().tolist())
            disciplina_filtro=st.selectbox("Filtrar disciplina",opcoes)
        with f2:
            tipo_filtro=st.selectbox("Tipo de bibliografia",["Todas","Básica","Complementar"])
        vis=df.copy()
        if disciplina_filtro!="Todas": vis=vis[vis["Disciplina"]==disciplina_filtro]
        if tipo_filtro!="Todas": vis=vis[vis["Tipo de Bibliografia"]==tipo_filtro]
        st.dataframe(vis[["Disciplina","Tipo de Bibliografia","Referência Extraída","Formato Válido?","Presente no Acervo?","Tipo de Acervo","Exemplares Físicos (Qtd)","Similaridade"]],use_container_width=True,hide_index=True)

        st.subheader("Resumo de inconsistências")
        ausentes=df[df["Presente no Acervo?"]=="Não"]
        invalidas=df[df["Formato Válido?"]=="Não"]
        ca,cb=st.columns(2)
        with ca:
            st.markdown("**Obras não localizadas no acervo**")
            st.dataframe(ausentes[["Disciplina","Tipo de Bibliografia","Referência Extraída"]],use_container_width=True,hide_index=True)
        with cb:
            st.markdown("**Referências com formatação pendente**")
            st.dataframe(invalidas[["Disciplina","Tipo de Bibliografia","Referência Extraída","Detalhe Validação"]],use_container_width=True,hide_index=True)

        csv_bytes=df[["Disciplina","Tipo de Bibliografia","Referência Extraída","Formato Válido?","Presente no Acervo?","Tipo de Acervo","Exemplares Físicos (Qtd)"]].to_csv(index=False,sep=";",encoding="utf-8-sig").encode("utf-8-sig")
        pdf_bytes=relatorio_pdf(df)
        d1,d2=st.columns(2)
        with d1:
            st.download_button("⬇️ Baixar planilha detalhada (.csv)",csv_bytes,
                file_name="auditoria_bibliografica.csv",mime="text/csv",use_container_width=True)
        with d2:
            st.download_button("⬇️ Baixar relatório gerencial (.pdf)",pdf_bytes,
                file_name="relatorio_gerencial_bibliografia.pdf",mime="application/pdf",use_container_width=True)

st.divider()
st.caption("Observação: a validação verifica requisitos mínimos de preenchimento, não certifica conformidade integral com todas as regras da ABNT. Correspondências aproximadas são indicadas por similaridade e devem ser revisadas antes de decisões de aquisição.")
