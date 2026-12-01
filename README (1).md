# 🏛️ Portal Acadêmico de Consulta ao Acervo e Auditoria de PPCs

![Python](https://img.shields.io/badge/Python-3.10%2B-0D3B2E?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.35%2B-C59B27?logo=streamlit&logoColor=white)
![Status](https://img.shields.io/badge/Status-Ativo-165B47)

Aplicação web desenvolvida para o **Sistema Integrado de Bibliotecas Universitárias** automatizar a consulta ao catálogo institucional e a auditoria bibliográfica de **Projetos Pedagógicos de Curso (PPCs)** a partir de ementários em PDF.

---

## ✨ Recursos do Sistema

- **🔍 Pesquisa Bibliográfica Avançada:**
  - Busca inteligente tolerante a **iniciais** e **ausência de acentuação** (ex.: pesquisar por `calc`, `resis` ou `hib` localiza obras imediatamente).
  - **Filtro Temático por Matéria:** Segmentação direta por disciplinas como *Cálculo, Resistência dos Materiais, Física, Álgebra Linear, Probabilidade e Estatística, Química e Programação*.
  - Painel lateral de filtros integrado à visualização detalhada de disponibilidade física, virtual e localização na estante.
- **📋 Auditoria Automatizada de Ementários (PDF):**
  - Processamento instantâneo ao enviar o arquivo PDF do PPC.
  - Extração automática dos componentes curriculares e separação entre **Bibliografia Básica** e **Bibliografia Complementar**.
  - Cruzamento por **ISBN** e **similaridade textual (Fuzzy Matching)** com o acervo cadastrado.
- **📥 Exportação Gerencial Imediata:**
  - Opção direta para baixar o **Relatório Técnico em PDF** (com identidade visual institucional) ou a **Planilha CSV** logo após o processamento, antes mesmo de expandir os detalhes na tela.
- **🗂️ Gestão Discreta da Base (JSON):**
  - Carregamento automático caso exista um arquivo `acervo.json` na raiz do projeto, ou upload inicial em cartão centralizado que se oculta automaticamente após a ativação da base.

---

## 🚀 Como Executar Localmente

1. **Clone o repositório:**
   ```bash
   git clone https://github.com/SEU-USUARIO/SEU-REPOSITORIO.git
   cd SEU-REPOSITORIO
   ```

2. **Instale as dependências:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Execute a aplicação:**
   ```bash
   streamlit run app.py
   ```

---

## 📁 Estrutura do Repositório

```text
├── .streamlit/
│   └── config.toml      # Configuração nativa do tema institucional (verde-esmeralda)
├── app.py               # Aplicação principal Streamlit
├── requirements.txt     # Dependências do projeto
├── acervo.json          # (Opcional) Base padrão carregada automaticamente
└── README.md            # Documentação do sistema
```
