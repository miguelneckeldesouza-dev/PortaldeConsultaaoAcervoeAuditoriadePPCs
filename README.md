# 📘 Sistema de Biblioteca e Auditoria Bibliográfica de PPCs

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.35%2B-FF4B4B?logo=streamlit&logoColor=white)
![Status](https://img.shields.io/badge/Status-Ativo-success)

Aplicação web desenvolvida para bibliotecas universitárias automatizarem a **consulta ao acervo institucional** e a **auditoria bibliográfica de Projetos Pedagógicos de Curso (PPCs)** a partir de ementários em PDF.

---

## ✨ Funcionalidades Principais

- **🔍 Pesquisa Inteligente no Acervo:**
  - Busca tolerante a **iniciais** e **ausência de acentuação** (ex.: buscar por `calc` ou `resis` encontra obras de *Cálculo* e *Resistência dos Materiais*).
  - **Filtro por Matéria / Área:** Separação rápida por disciplinas como *Cálculo, Resistência dos Materiais, Física, Álgebra Linear, Probabilidade, Química e Programação*.
- **📄 Auditoria Automática de Ementários (PDF):**
  - Processamento imediato assim que o PDF é enviado.
  - Extração automática das disciplinas e divisão entre **Bibliografia Básica** e **Bibliografia Complementar**.
  - Cruzamento por **ISBN** e **similaridade textual (Fuzzy Matching)** com o catálogo físico e virtual.
- **📊 Relatórios Gerenciais Instantâneos:**
  - Opção direta para exportar o relatório completo em **PDF** ou planilha **CSV** logo após o processamento.
- **🔒 Gestão Discreta da Base (JSON):**
  - Carregamento automático via `acervo.json` na raiz do projeto ou upload único que se oculta após a importação.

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

3. **Inicie a aplicação:**
   ```bash
   streamlit run app.py
   ```

---

## 📁 Estrutura Recomendada do Repositório

```text
├── app.py               # Código principal da aplicação Streamlit
├── requirements.txt     # Bibliotecas necessárias
├── acervo.json          # (Opcional) Base padrão carregada automaticamente
└── README.md            # Documentação do projeto
```
