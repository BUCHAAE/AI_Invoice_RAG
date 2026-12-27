import os
import pandas as pd
from datetime import datetime
import gradio as gr
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from langchain_core.prompts import PromptTemplate
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain.chains import RetrievalQA
from langchain_ollama import OllamaLLM
from langchain.chains.llm import LLMChain
from langchain.chains.combine_documents.stuff import StuffDocumentsChain
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain.chains.retrieval import create_retrieval_chain

# --- Configuration ---
persist_directory = "chroma_db"
invoice_csv = "invoice_summary.csv"
attendance_csv = "attendance_detail.csv"
embedding_model_name = "BAAI/bge-small-en"

# --- Load CSVs ---

import os

print("Working directory:", os.getcwd())

# This is where the current script (e.g., main.py) is located
base_dir = os.path.dirname(os.path.abspath(__file__))

# Go up one level (the parent folder of this script)
parent_dir = os.path.abspath(os.path.join(base_dir, ".."))

# Construct absolute paths to the CSV files
invoice_csv = os.path.join(parent_dir, "invoice_summary.csv")
attendance_csv = os.path.join(parent_dir, "attendance_detail.csv")

# Optional: Debug printout
print("Invoice path:", invoice_csv)
print("Attendance path:", attendance_csv)

# --- Load CSVs ---
if not os.path.exists(invoice_csv) or not os.path.exists(attendance_csv):
    raise FileNotFoundError("❌ Required CSV files are missing. Please generate them first.")



# --if not os.path.exists(invoice_csv) or not os.path.exists(attendance_csv):
# --    raise FileNotFoundError("❌ Required CSV files are missing. Please generate them first.")

invoice_df = pd.read_csv(invoice_csv)
attendance_df = pd.read_csv(attendance_csv)

invoice_df['TotalAmountDue'] = pd.to_numeric(invoice_df['TotalAmountDue'], errors='coerce').fillna(0)
attendance_df["ParsedDate"] = pd.to_datetime(attendance_df["Date"], dayfirst=True, errors="coerce")

# --- Prepare Documents ---
documents = []
metadatas = []

first_attendance = attendance_df["ParsedDate"].min()
sorted_years = sorted(set(attendance_df["ParsedDate"].dropna().dt.year))
most_common_day = attendance_df["Day"].mode()[0] if not attendance_df["Day"].mode().empty else "N/A"
longest_gap = attendance_df["ParsedDate"].diff().dt.days.max()

summary_doc = f"""
Snoopy's first attendance: {first_attendance.strftime('%d %B %Y') if pd.notnull(first_attendance) else 'N/A'}
The total cost of all the invoices is: ${invoice_df['TotalAmountDue'].sum():.2f}
The total number of all the invoices is: {len(invoice_df)}
Years attended: {', '.join(str(y) for y in sorted_years)}
Most common day: {most_common_day}
Longest gap between visits: {longest_gap} days
"""
documents.append(summary_doc)
metadatas.append({"type": "summary"})

for _, row in invoice_df.iterrows():
    try:
        rate = row['OriginalCostPerDay'] * (1 - row['PercentageDiscount'] / 100)
        invoice_doc = f"""
Invoice Number: {row['InvoiceNumber']}
Month: {row['MonthBilledFor']} {row['Year']}
Dog: {row['DogName']}
Total: ${row['TotalAmountDue']:.2f}
Discounted Day Rate: ${rate:.2f} ({row['PercentageDiscount']}% discount)
Days Attended: {row['DatesAttendedCount']}
"""
        documents.append(invoice_doc)
        metadatas.append({
            "type": "invoice",
            "invoice_number": row['InvoiceNumber'],
            "year": row['Year'],
            "month": row['MonthBilledFor']
        })
    except:
        continue

for _, row in attendance_df.iterrows():
    try:
        date_obj = pd.to_datetime(row['Date'], dayfirst=True)
        att_doc = f"{row['DogName']} attended on {row['Date']} ({row['Day']})"
        documents.append(att_doc)
        metadatas.append({
            "type": "attendance",
            "invoice_number": row['InvoiceNumber'],
            "date": date_obj.strftime('%Y-%m-%d'),
            "year": date_obj.year,
            "month": date_obj.month
        })
    except:
        continue

splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
split_docs = []
split_meta = []

for doc, meta in zip(documents, metadatas):
    chunks = splitter.split_text(doc)
    for chunk in chunks:
        split_docs.append(chunk)
        split_meta.append(meta)

if os.path.exists(persist_directory):
    import shutil
    shutil.rmtree(persist_directory)

embedding = HuggingFaceEmbeddings(model_name=embedding_model_name)
vectorstore = Chroma.from_texts(split_docs, embedding=embedding, metadatas=split_meta, persist_directory=persist_directory)

print(f"✅ Improved vectorstore created with {len(split_docs)} documents.")

# --- Available models ---
available_models = [
    "llama3:latest",
    "deepseek-coder:6.7b-instruct",
    "llama3:instruct",
    "mixtral:latest",
    "mistral:latest"
]
selected_model = "llama3:latest"

# --- Q&A Function ---
def ask_question(model_choice, query, succinct, persona, show_sources):
    llm = OllamaLLM(model=model_choice)

    persona_map = {
        "Default": "",
        "Auditor": "You are a meticulous financial auditor.",
        "Sherlock Holmes": "You are Sherlock Holmes, analysing the daycare invoices with sharp deductive reasoning."
    }

    system_intro = persona_map.get(persona, "")
    if succinct:
        query = "Please be as succinct as possible. " + query

    # Build the prompt using the latest format
    full_prompt = f"""{system_intro}

Use only the following context to answer the question.

Context:
{{context}}

Question:
{{input}}"""

    prompt_template = PromptTemplate.from_template(full_prompt)

    # Create stuff chain with prompt + LLM
    combine_docs_chain = create_stuff_documents_chain(llm=llm, prompt=prompt_template)

    # Create retrieval chain with retriever + combiner
    chain = create_retrieval_chain(retriever=vectorstore.as_retriever(), combine_docs_chain=combine_docs_chain)

    # Final query input (must use "input" key)
    result = chain.invoke({"input": query})

    output = f"[Model: {model_choice} | Persona: {persona}]\n{result['answer'].strip()}"

    if show_sources and "context" in result:
        docs = "\n\n🔍 Sources:\n" + "\n".join(
            f"- {doc.page_content[:120]}..." for doc in result["context"]
        )
        output += docs

    return output

# --- Launch Gradio UI ---
gr.Interface(
    fn=ask_question,
    inputs=[
        gr.Dropdown(choices=available_models, value=selected_model, label="Choose Model"),
        gr.Textbox(label="Your question"),
        gr.Checkbox(label="Make answer succinct", value=True),
        gr.Radio(choices=["Default", "Auditor", "Sherlock Holmes"], value="Default", label="Persona"),
        gr.Checkbox(label="Show source documents", value=True)
    ],
    outputs=gr.Textbox(label="Answer"),
    title="Snoopy Invoice Q&A (RAG + Ollama)"
).launch(inbrowser=True)
