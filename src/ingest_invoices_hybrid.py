"""
Author: Andrew Buchanan
Purpose: Preprocess invoice and attendance CSVs, generate static facts, and build a vectorstore for RAG
"""

import os
import pandas as pd
from datetime import datetime
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from langchain.text_splitter import RecursiveCharacterTextSplitter

# --- Configuration ---
persist_directory = "chroma_db"
invoice_csv = "invoice_summary.csv"
attendance_csv = "attendance_detail.csv"
embedding_model_name = "BAAI/bge-small-en"

# --- Load CSVs ---
if not os.path.exists(invoice_csv) or not os.path.exists(attendance_csv):
    raise FileNotFoundError("❌ Required CSV files are missing. Please generate them first.")

print(f"📄 Reading {invoice_csv} and {attendance_csv}...")
invoice_df = pd.read_csv(invoice_csv)
attendance_df = pd.read_csv(attendance_csv)

invoice_df['TotalAmountDue'] = pd.to_numeric(invoice_df['TotalAmountDue'], errors='coerce').fillna(0)
attendance_df["ParsedDate"] = pd.to_datetime(attendance_df["Date"], format="%d/%m/%Y", errors="coerce")

# --- Build documents and metadata ---
documents = []
metadatas = []

# -- Invoices --
for _, row in invoice_df.iterrows():
    doc = (
        f"Invoice Number: {row['InvoiceNumber']}. "
        f"Month: {row['MonthBilledFor']} {row['Year']}. "
        f"Dog: {row['DogName']}. "
        f"Total: ${row['TotalAmountDue']:.2f}. "
        f"Discounted Day Rate: ${row['OriginalCostPerDay']} - {row['PercentageDiscount']}% discount. "
        f"Days Attended: {row['DatesAttendedCount']}."
    )
    documents.append(doc)
    metadatas.append({
        "type": "invoice",
        "source": f"invoice_{row['InvoiceNumber']}",
        "year": row["Year"],
        "month": row["MonthBilledFor"]
    })

# -- Attendance --
attendance_years = set()
for _, row in attendance_df.iterrows():
    date_str = row['Date']
    try:
        date_obj = datetime.strptime(date_str, "%d/%m/%Y")
        attendance_years.add(date_obj.year)
        doc = f"{row['DogName']} attended on {date_str} ({row['Day']}) in {date_obj.year} under invoice {row['InvoiceNumber']}."
        documents.append(doc)
        metadatas.append({
            "type": "attendance",
            "source": f"attendance_{row['InvoiceNumber']}_{date_str}",
            "year": date_obj.year,
            "month": date_obj.month
        })
    except:
        continue

# -- Static & Derived Facts --
first_attendance = attendance_df["ParsedDate"].min()
last_attendance = attendance_df["ParsedDate"].max()

if pd.notnull(first_attendance):
    documents.append(f"Snoopy first attended daycare on {first_attendance.strftime('%d/%m/%Y')}.")
    metadatas.append({"type": "fact", "source": "first_attendance"})

if pd.notnull(last_attendance):
    documents.append(f"Snoopy most recently attended daycare on {last_attendance.strftime('%d/%m/%Y')}.")
    metadatas.append({"type": "fact", "source": "last_attendance"})

documents.append(f"There are {len(invoice_df)} invoices in total.")
metadatas.append({"type": "fact", "source": "invoice_count"})

documents.append(f"The total cost for all invoices is ${invoice_df['TotalAmountDue'].sum():.2f}.")
metadatas.append({"type": "fact", "source": "total_invoice_cost"})

if attendance_years:
    sorted_years = sorted(attendance_years)
    documents.append("Snoopy attended doggy daycare in the following years: " + ", ".join(str(y) for y in sorted_years))
    metadatas.append({"type": "fact", "source": "attendance_years"})

avg_gap = attendance_df["ParsedDate"].diff().dt.days.mean()
if pd.notnull(avg_gap):
    documents.append(f"The average gap between visits is {avg_gap:.1f} days.")
    metadatas.append({"type": "fact", "source": "average_gap_between_visits"})

total_days = attendance_df["ParsedDate"].notnull().sum()
documents.append(f"Snoopy attended daycare for a total of {total_days} days.")
metadatas.append({"type": "fact", "source": "total_days_attended"})

year_costs = invoice_df.groupby("Year")["TotalAmountDue"].sum()
if not year_costs.empty:
    top_year = year_costs.idxmax()
    top_year_cost = year_costs.max()
    documents.append(f"The year with the highest total cost was {top_year} (${top_year_cost:.2f}).")
    metadatas.append({"type": "fact", "source": "year_with_highest_cost"})

if not invoice_df.empty:
    top_invoice = invoice_df.loc[invoice_df["DatesAttendedCount"].idxmax()]
    documents.append(
        f"The invoice with the most days attended was {top_invoice['InvoiceNumber']} with {top_invoice['DatesAttendedCount']} days in {top_invoice['MonthBilledFor']} {top_invoice['Year']}."
    )
    metadatas.append({"type": "fact", "source": "invoice_with_most_days"})

# Attendance frequency analysis
attendance_df['Year'] = attendance_df['ParsedDate'].dt.year
attendance_df['Month'] = attendance_df['ParsedDate'].dt.month
attendance_counts = attendance_df.groupby(['Year', 'Month']).size()

# Most attendance in a year
year_totals = attendance_df.groupby('Year').size()
if not year_totals.empty:
    most_year = year_totals.idxmax()
    least_year = year_totals.idxmin()
    documents.append(f"The year Snoopy attended the most was {most_year} with {year_totals.max()} days.")
    metadatas.append({"type": "fact", "source": "year_attended_most"})
    documents.append(f"The year Snoopy attended the least was {least_year} with {year_totals.min()} days.")
    metadatas.append({"type": "fact", "source": "year_attended_least"})

# Month + Year with most/least attendance
if not attendance_counts.empty:
    most_month = attendance_counts.idxmax()
    least_month = attendance_counts.idxmin()
    most_count = attendance_counts.max()
    least_count = attendance_counts.min()
    documents.append(f"The month and year Snoopy attended the most was {most_month[1]:02d}/{most_month[0]} with {most_count} days.")
    metadatas.append({"type": "fact", "source": "month_year_attended_most"})
    documents.append(f"The month and year Snoopy attended the least was {least_month[1]:02d}/{least_month[0]} with {least_count} days.")
    metadatas.append({"type": "fact", "source": "month_year_attended_least"})

# --- Chunk & Embed ---
text_splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
split_docs = []
split_meta = []

for doc, meta in zip(documents, metadatas):
    for chunk in text_splitter.split_text(doc):
        split_docs.append(chunk)
        split_meta.append(meta)

if os.path.exists(persist_directory):
    import shutil
    shutil.rmtree(persist_directory)

embedding = HuggingFaceEmbeddings(model_name=embedding_model_name)
vectorstore = Chroma.from_texts(
    texts=split_docs,
    embedding=embedding,
    metadatas=split_meta,
    persist_directory=persist_directory
)

print(f"✅ Vectorstore created with {len(split_docs)} chunks and {len(documents)} unique facts/documents.")