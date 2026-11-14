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
            "subtitulo": campo(obra, "SUBTÍTULO", "SUBTITULO", "subtitulo"),
            "autor": campo(obra, "AUTOR (A)", "AUTOR", "autor"),
            "tipo": "Físico" if "FISICO" in tipo else ("Virtual" if "VIRTUAL" in tipo else tipo.title()),
            "exemplares": campo(obra, "EXEMPLARES", "exemplares"),
            "isbn": isbn,
            "editora": campo(obra, "EDITORA/SELO", "EDITORA", "editora"),
            "ano": campo(obra, "ANO DE PUBLICAÇÃO", "ANO", "ano"),
            "abnt": campo(obra, "ABNT", "abnt"),
            "localizacao": campo(obra, "LOCALIZACAO", "LOCALIZAÇÃO", "localizacao"),
            "capa": campo(obra, "IMAGEM DA CAPA", "capa"),
            "normalizado": tit_norm
        }
        metadados.append(item)
        titulos.append(tit_norm)
        if isbn:
            indice_isbn[isbn].append(item)
    return indice_isbn, titulos, metadados

def cruzar_com_acervo(ref, indice_isbn, titulos, metadados):
    """Localiza uma referência por ISBN ou similaridade de título, subtítulo e autoria."""
    isbns = re.findall(r"\\bISBN\\s*[:.]?\\s*([0-9Xx][0-9Xx\\- ]{8,})", ref, re.I)
    for isbn_raw in isbns:
        isbn = normalizar_isbn(isbn_raw)
        if isbn in indice_isbn:
            return consolidar_achados(indice_isbn[isbn], "ISBN")

    titulo = normalizar(titulo_da_referencia(ref))
    referencia_norm = normalizar(ref)
    if not titulos or not (titulo or referencia_norm):
        return None, 0

    # Busca pelo título extraído e, em seguida, pela referência completa.
    consultas = [q for q in (titulo, referencia_norm) if q]
    melhor = (None, 0)
    for consulta in consultas:
        candidatos = process.extract(consulta, titulos, scorer=fuzz.token_set_ratio, limit=5)
        for _, nota, pos in candidatos:
            item = metadados[pos]
            # A autoria e o subtítulo ajudam a desempatar títulos parecidos.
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
    # Mantém uma margem conservadora para reduzir associações incorretas.
    if item and score >= 78:
        return item, round(score, 1)
    return None, round(score, 1)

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
st.title("📚 Biblioteca e Auditoria Bibliográfica")
st.write(
    "Pesquise diretamente no acervo ou envie um ementário em PDF para identificar "
    "as bibliografias básica e complementar e verificar quais obras estão disponíveis."
)

st.sidebar.header("Base do acervo")
arquivo_json = st.sidebar.file_uploader(
    "Carregar acervo (JSON)", type=["json"], help="Arquivo obrigatório para pesquisar e cruzar as obras."
)
if arquivo_json is None:
    st.info("Para começar, carregue o arquivo JSON do acervo na barra lateral.")
    st.stop()

try:
    obras = carregar_acervo(arquivo_json.getvalue())
    indice_isbn, titulos, metadados = preparar_acervo(obras)
except Exception as erro:
    st.error(f"Não foi possível ler o JSON do acervo: {erro}")
    st.stop()

if not metadados:
    st.error("O arquivo JSON foi lido, mas não foram encontrados registros com título.")
    st.stop()

st.caption(f"Acervo carregado: {len(metadados):,} títulos indexados.")

aba_busca, aba_ementario, aba_acervo = st.tabs(
    ["🔎 Pesquisar livros", "📄 Analisar ementário", "📚 Explorar acervo"]
)

with aba_busca:
    st.subheader("Pesquisa livre no acervo")
    st.write("Não é necessário enviar ementário. Pesquise por título, autor, assunto, editora ou ISBN.")
    termo = st.text_input(
        "O que deseja encontrar?",
        placeholder="Ex.: cálculo, resistência dos materiais, Hibbeler, 978..."
    )
    f1, f2, f3 = st.columns(3)
    with f1:
        tipo_busca = st.selectbox("Tipo de material", ["Todos", "Físico", "Virtual"])
    with f2:
        limite = st.selectbox("Quantidade de resultados", [10, 20, 50, 100], index=1)
    with f3:
        ordenar = st.selectbox("Ordenar por", ["Relevância", "Título", "Ano (mais recente)"])

    if termo.strip():
        q = normalizar(termo)
        resultados_busca = []
        for item in metadados:
            campos = [
                item.get("titulo", ""), item.get("subtitulo", ""), item.get("autor", ""),
                item.get("editora", ""), item.get("isbn", ""), item.get("abnt", "")
            ]
            texto = normalizar(" ".join(campos))
            if tipo_busca != "Todos" and item.get("tipo") != tipo_busca:
                continue
            # Prioriza título/ISBN e mantém busca ampla em autor, subtítulo e ABNT.
            score_titulo = fuzz.WRatio(q, normalizar(item.get("titulo", "")))
            score_geral = fuzz.token_set_ratio(q, texto)
            score = max(score_titulo, score_geral)
            if q in texto:
                score = max(score, 96)
            if score >= 35:
                resultados_busca.append({**item, "relevancia": round(score, 1)})

        if ordenar == "Título":
            resultados_busca.sort(key=lambda x: normalizar(x["titulo"]))
        elif ordenar == "Ano (mais recente)":
            resultados_busca.sort(key=lambda x: (x.get("ano", ""), normalizar(x["titulo"])), reverse=True)
        else:
            resultados_busca.sort(key=lambda x: (-x["relevancia"], normalizar(x["titulo"])))

        resultados_busca = resultados_busca[:limite]
        st.write(f"**{len(resultados_busca)} resultado(s)**")
        if not resultados_busca:
            st.warning("Nenhuma obra encontrada. Tente outro termo ou uma palavra mais curta.")
        for n, item in enumerate(resultados_busca, start=1):
            with st.container(border=True):
                c_img, c_info = st.columns([1, 5])
                with c_img:
                    if item.get("capa", "").startswith("http"):
                        st.image(item["capa"], width=105)
                with c_info:
                    st.markdown(f"**{n}. {item['titulo']}**")
                    if item.get("subtitulo"):
                        st.caption(item["subtitulo"])
                    st.write(f"**Autor(es):** {item.get('autor') or 'Não informado'}")
                    st.write(
                        f"**Tipo:** {item.get('tipo') or 'Não informado'}  |  "
                        f"**Editora:** {item.get('editora') or 'Não informada'}  |  "
                        f"**Ano:** {item.get('ano') or 'Não informado'}"
                    )
                    st.write(
                        f"**ISBN:** {item.get('isbn') or 'Não informado'}  |  "
                        f"**Exemplares físicos:** {item.get('exemplares') or 'Não informado'}"
                    )
                    if item.get("localizacao"):
                        st.write(f"**Localização:** {item['localizacao']}")
                    if item.get("abnt"):
                        with st.expander("Referência bibliográfica"):
                            st.text(re.sub(r"<[^>]+>", " ", item["abnt"]))
                    st.caption(f"Relevância da busca: {item['relevancia']:.0f}%")

with aba_ementario:
    st.subheader("Leitura do ementário e cruzamento com o acervo")
    st.write(
        "Envie um PDF com as ementas. O sistema tentará identificar cada disciplina, "
        "separar as referências básicas e complementares e localizar as obras no acervo."
    )
    arquivo_pdf = st.file_uploader("Ementário do curso (PDF)", type=["pdf"], key="ementario_pdf")
    if arquivo_pdf is not None:
        if st.button("Ler e cruzar ementário com o acervo", type="primary"):
            try:
                with st.spinner("Lendo o PDF e comparando as referências com o acervo..."):
                    df, obras_lidas, disciplinas, texto_pdf = processar(
                        arquivo_pdf.getvalue(), arquivo_json.getvalue()
                    )
                st.session_state["resultado_ementario"] = (df, disciplinas, arquivo_pdf.name)
                st.success(
                    f"Leitura concluída: {len(disciplinas)} disciplina(s) e "
                    f"{len(df)} referência(s) identificada(s)."
                )
            except Exception as erro:
                st.error(f"Não foi possível analisar o ementário: {erro}")

    if "resultado_ementario" in st.session_state:
        df, disciplinas, nome_pdf = st.session_state["resultado_ementario"]
        st.caption(f"Documento analisado: {nome_pdf}")
        if df.empty:
            st.warning(
                "Nenhuma referência bibliográfica foi extraída. Verifique se o PDF contém "
                "texto selecionável e se utiliza os títulos 'Bibliografia Básica' e "
                "'Bibliografia Complementar'."
            )
        else:
            a, b, c, d = st.columns(4)
            a.metric("Disciplinas", len(disciplinas))
            b.metric("Referências", len(df))
            c.metric("Localizadas no acervo", int((df["Presente no Acervo?"] == "Sim").sum()))
            d.metric("Não localizadas", int((df["Presente no Acervo?"] == "Não").sum()))

            st.markdown("#### Resultado por disciplina")
            filtro_disc = st.selectbox(
                "Escolha a disciplina", ["Todas"] + sorted(df["Disciplina"].dropna().unique().tolist()),
                key="filtro_disc_ementario"
            )
            vis = df if filtro_disc == "Todas" else df[df["Disciplina"] == filtro_disc]
            for disciplina, grupo in vis.groupby("Disciplina", sort=True):
                with st.expander(f"{disciplina} — {len(grupo)} referência(s)", expanded=(filtro_disc != "Todas")):
                    for tipo in ["Básica", "Complementar"]:
                        sub = grupo[grupo["Tipo de Bibliografia"] == tipo]
                        st.markdown(f"**Bibliografia {tipo.lower()}**")
                        if sub.empty:
                            st.caption("Nenhuma referência identificada nesta categoria.")
                            continue
                        for _, linha in sub.iterrows():
                            presente = linha["Presente no Acervo?"] == "Sim"
                            st.markdown(
                                f"{'🟢' if presente else '🔴'} **{linha['Referência Extraída']}**"
                            )
                            if presente:
                                st.caption(
                                    f"No acervo: {linha['Obra no Acervo']} | "
                                    f"{linha['Tipo de Acervo']} | "
                                    f"Exemplares físicos: {linha['Exemplares Físicos (Qtd)']} | "
                                    f"Similaridade: {linha['Similaridade']}%"
                                )
                            else:
                                st.caption(
                                    f"Não localizada automaticamente (melhor similaridade: "
                                    f"{linha['Similaridade']}%). Confira manualmente."
                                )

            st.markdown("#### Tabela completa")
            colunas = [
                "Disciplina", "Tipo de Bibliografia", "Referência Extraída",
                "Formato Válido?", "Presente no Acervo?", "Obra no Acervo",
                "Tipo de Acervo", "Exemplares Físicos (Qtd)", "Similaridade"
            ]
            st.dataframe(df[colunas], use_container_width=True, hide_index=True)

            csv_bytes = df[colunas].to_csv(
                index=False, sep=";", encoding="utf-8-sig"
            ).encode("utf-8-sig")
            pdf_bytes = relatorio_pdf(df, nome_pdf)
            x, y = st.columns(2)
            with x:
                st.download_button(
                    "⬇️ Baixar resultado em CSV", csv_bytes,
                    file_name="analise_ementario_acervo.csv", mime="text/csv",
                    use_container_width=True
                )
            with y:
                st.download_button(
                    "⬇️ Baixar relatório em PDF", pdf_bytes,
                    file_name="relatorio_ementario_acervo.pdf", mime="application/pdf",
                    use_container_width=True
                )

with aba_acervo:
    st.subheader("Explorar todos os títulos")
    st.write("Consulte a base completa, com filtros independentes do ementário.")
    busca_tabela = st.text_input("Filtrar títulos/autor", key="filtro_acervo", placeholder="Digite parte do título ou nome do autor")
    tipo_tabela = st.multiselect(
        "Tipos de acervo", ["Físico", "Virtual"],
        default=["Físico", "Virtual"], key="tipos_acervo"
    )
    lista = []
    q_tabela = normalizar(busca_tabela)
    for item in metadados:
        if item.get("tipo") not in tipo_tabela:
            continue
        if q_tabela and q_tabela not in normalizar(
            " ".join([item.get("titulo", ""), item.get("subtitulo", ""), item.get("autor", ""), item.get("isbn", "")])
        ):
            continue
        lista.append(item)
    st.caption(f"{len(lista):,} obra(s) exibida(s) de {len(metadados):,} no acervo.")
    if lista:
        df_acervo = pd.DataFrame([{
            "Título": x["titulo"], "Autor(es)": x["autor"], "Tipo": x["tipo"],
            "Editora": x["editora"], "Ano": x["ano"], "ISBN": x["isbn"],
            "Exemplares": x["exemplares"], "Localização": x["localizacao"]
        } for x in lista])
        st.dataframe(df_acervo, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Exportar consulta do acervo (CSV)",
            df_acervo.to_csv(index=False, sep=";", encoding="utf-8-sig").encode("utf-8-sig"),
            file_name="consulta_acervo.csv", mime="text/csv"
        )
    else:
        st.info("Nenhuma obra corresponde aos filtros selecionados.")

st.divider()
st.caption(
    "A busca utiliza correspondência textual aproximada. No cruzamento com ementários, "
    "a similaridade é indicativa: referências não localizadas ou com títulos semelhantes "
    "devem ser conferidas manualmente. A validação de formato verifica requisitos mínimos, "
    "não certifica conformidade integral com a ABNT."
)
