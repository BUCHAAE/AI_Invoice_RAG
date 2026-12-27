import os
import gradio as gr
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.prompts import PromptTemplate
from langchain_ollama import OllamaLLM
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain.chains.retrieval import create_retrieval_chain

# --- Configuration ---
persist_directory = "chroma_db"
embedding_model_name = "BAAI/bge-small-en"

# --- Load Prebuilt Vectorstore ---
embedding = HuggingFaceEmbeddings(model_name=embedding_model_name)
vectorstore = Chroma(persist_directory=persist_directory, embedding_function=embedding)
print("✅ Vectorstore loaded.")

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

    prompt_template = PromptTemplate.from_template(f"""{system_intro}

Use only the following context to answer the question.

Context:
{{context}}

Question:
{{input}}""")

    combine_docs_chain = create_stuff_documents_chain(llm=llm, prompt=prompt_template)
    chain = create_retrieval_chain(retriever=vectorstore.as_retriever(), combine_docs_chain=combine_docs_chain)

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
