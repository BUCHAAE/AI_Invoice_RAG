import os
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings

# === Configuration ===
persist_directory = "../chroma_db"
embedding_model_name = "BAAI/bge-small-en"

# === Load vectorstore ===
if not os.path.exists(persist_directory):
    raise FileNotFoundError("❌ Chroma DB not found. Run ingest script first.")

embedding = HuggingFaceEmbeddings(model_name=embedding_model_name)
vectorstore = Chroma(persist_directory=persist_directory, embedding_function=embedding)

# === Access collection ===
collection = vectorstore._collection
data = collection.get(include=["documents", "metadatas"])  # 🔧 'ids' removed

# === Print content ===
print(f"\n--- Found {len(data['documents'])} documents in Chroma DB ---\n")

for idx, (doc, meta, id_) in enumerate(zip(data["documents"], data["metadatas"], data["ids"])):
    print(f"🔹 Document #{idx + 1}")
    print(f"ID: {id_}")
    print(f"Text: {doc}")
    print(f"Metadata: {meta}")
    print("-" * 60)
