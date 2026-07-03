import os
import json
import logging
import sqlite3
from datetime import datetime
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, HTTPException, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import settings
import pdf_generator

# Setup logger
logger = logging.getLogger("main")

app = FastAPI(
    title="Magic Legal API",
    description="AI-powered legal document generation service",
    version="1.0.0"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Request Models
class GenerateRequest(BaseModel):
    document_type: str
    answers: Dict[str, Any]

class DownloadRequest(BaseModel):
    text: str

# Database Helper Functions
def init_db():
    try:
        conn = sqlite3.connect(settings.DATABASE_URL)
        c = conn.cursor()
        c.execute('''
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_type TEXT NOT NULL,
                title TEXT NOT NULL,
                answers TEXT NOT NULL,
                generated_text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.commit()
        conn.close()
        logger.info("SQLite database initialized successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize SQLite database: {e}")

# Call init_db on startup
@app.on_event("startup")
def startup_event():
    init_db()

# Load templates configuration
TEMPLATES_FILE = os.path.join(os.path.dirname(__file__), "legal_templates.json")

def load_templates() -> Dict[str, Any]:
    if not os.path.exists(TEMPLATES_FILE):
        logger.error(f"Templates file not found at {TEMPLATES_FILE}")
        return {}
    try:
        with open(TEMPLATES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"Error loading templates: {e}")
        return {}

# LLM Calling Logic (Groq Primary, Gemini Fallback)
def call_groq(system_prompt: str, user_prompt: str) -> str:
    if not settings.GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY is not set.")
    
    from groq import Groq
    client = Groq(api_key=settings.GROQ_API_KEY)
    
    logger.info(f"Calling Groq API using model: {settings.LLM_MODEL}")
    response = client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        max_tokens=4000
    )
    return response.choices[0].message.content.strip()

def call_gemini(system_prompt: str, user_prompt: str) -> str:
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not set.")
    
    import google.generativeai as genai
    genai.configure(api_key=settings.GEMINI_API_KEY)
    
    logger.info(f"Calling Gemini API using model: {settings.GEMINI_MODEL}")
    model = genai.GenerativeModel(
        model_name=settings.GEMINI_MODEL,
        system_instruction=system_prompt
    )
    
    response = model.generate_content(
        user_prompt,
        generation_config=genai.types.GenerationConfig(
            temperature=0.3,
            max_output_tokens=4000
        )
    )
    return response.text.strip()

def generate_legal_text(doc_type: str, answers: Dict[str, Any], template: Dict[str, Any]) -> str:
    # 1. Format answers for user prompt
    answers_formatted = ""
    for question in template.get("questions", []):
        q_id = question.get("id")
        q_label = question.get("label")
        val = answers.get(q_id, "Not Provided")
        answers_formatted += f"- {q_label}: {val}\n"
    
    # 2. System and User prompts definition
    system_prompt = (
        "You are an expert Indian legal document drafting counsel and professional legal draftsperson "
        "specializing in contract drafting under Indian laws (e.g., Indian Contract Act, 1872, Registration Act, 1908, "
        "Transfer of Property Act, 1882, etc.).\n"
        "Your task is to draft a comprehensive, legally sound, and professional legal document in proper legal English "
        "based on the details provided by the user.\n\n"
        "Follow these strict drafting guidelines:\n"
        "1. Tone and Language: Use formal, precise legal English. Employ standard legal terms of art and phrasing "
        "(e.g., 'hereinafter referred to as', 'WITNESSETH', 'WHEREAS', 'IN WITNESS WHEREOF', 'mutatis mutandis', 'severability', 'indemnify').\n"
        "2. Formatting and Structure:\n"
        "   - Begin with a professional, bold, centered title (e.g., 'DEED OF RENTAL AGREEMENT', 'NON-DISCLOSURE AGREEMENT').\n"
        "   - Include a formal Preamble stating the date, place of execution, and detailed descriptions of the Parties (names, parentage/business registrations, addresses).\n"
        "   - Use Recitals ('WHEREAS...') to state the background and intent of the parties.\n"
        "   - Use structured, numbered sections and clauses (e.g., Clause 1, Clause 2, Section 1.1, etc.) for readability.\n"
        "   - Ensure clear bold headings for each clause.\n"
        "3. Standard Legal Protection Clauses:\n"
        "   - Dispute Resolution: Specify a clear arbitration/conciliation clause under the Indian Arbitration and Conciliation Act, 1996, "
        "naming the jurisdiction for disputes.\n"
        "   - Jurisdiction: Explicitly state the courts of the city/state specified in the answers (or default to a capital city of India) will have exclusive jurisdiction.\n"
        "   - Severability: State that if any clause is invalid, the rest remains in force.\n"
        "   - Force Majeure: Include a standard clause for natural disasters or unavoidable events.\n"
        "   - Entire Agreement: State that this document supersedes all prior agreements.\n"
        "4. Input Incorporation: Integrate all user-provided answers seamlessly into the document. Do not leave placeholders (like '[Landlord Name]') for variables that the user has already provided.\n"
        "5. Signatures: Conclude with a standard signature block for all parties and witnesses.\n"
        "6. Footer Disclaimer: Do NOT include any AI disclaimers inside the contract itself, as the application will handle the disclaimer in the PDF styling. The contract text itself must look like a high-quality, final draft ready for signature.\n"
    )
    
    user_prompt = (
        f"Please draft a complete {template.get('title')} incorporating the following specific details:\n\n"
        f"{answers_formatted}\n"
        "Make sure the draft is comprehensive, fully articulated with detailed standard clauses, and has no empty or bracketed placeholders for the fields provided. Ensure formatting uses legal style numbering (Clause 1, Clause 2, etc.)."
    )
    
    # 3. LLM Call sequence (Groq primary, Gemini fallback)
    primary_provider = settings.LLM_PROVIDER.lower()
    
    if primary_provider == "groq":
        try:
            return call_groq(system_prompt, user_prompt)
        except Exception as e:
            logger.error(f"Primary LLM provider (Groq) failed: {e}. Trying fallback provider (Gemini)...")
            try:
                return call_gemini(system_prompt, user_prompt)
            except Exception as e_fallback:
                logger.error(f"Fallback LLM provider (Gemini) failed: {e_fallback}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Both primary (Groq) and fallback (Gemini) AI providers failed. Error: {str(e_fallback)}"
                )
    elif primary_provider == "gemini":
        try:
            return call_gemini(system_prompt, user_prompt)
        except Exception as e:
            logger.error(f"Primary LLM provider (Gemini) failed: {e}. Trying fallback provider (Groq)...")
            try:
                return call_groq(system_prompt, user_prompt)
            except Exception as e_fallback:
                logger.error(f"Fallback LLM provider (Groq) failed: {e_fallback}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Both primary (Gemini) and fallback (Groq) AI providers failed. Error: {str(e_fallback)}"
                )
    else:
        # Default fallback sequence when misconfigured
        logger.warning("Unrecognized LLM_PROVIDER. Running auto-sequence: Groq -> Gemini.")
        try:
            return call_groq(system_prompt, user_prompt)
        except Exception:
            try:
                return call_gemini(system_prompt, user_prompt)
            except Exception as ex:
                raise HTTPException(status_code=500, detail=f"LLM generation failed on all configurations: {ex}")

# API Routes

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}

@app.get("/api/templates")
def get_templates():
    templates = load_templates()
    if not templates:
        raise HTTPException(status_code=500, detail="Templates configuration could not be loaded.")
    
    # Transform templates for frontend list ease
    return [
        {
            "id": key,
            "title": val["title"],
            "description": val["description"],
            "questions": val["questions"]
        }
        for key, val in templates.items()
    ]

@app.post("/api/generate-document")
def generate_document(req: GenerateRequest):
    templates = load_templates()
    if req.document_type not in templates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid document type '{req.document_type}'. Available: {list(templates.keys())}"
        )
    
    template = templates[req.document_type]
    
    # Validate required inputs
    missing_fields = []
    for question in template.get("questions", []):
        q_id = question.get("id")
        if question.get("required", False) and q_id not in req.answers:
            missing_fields.append(question.get("label"))
            
    if missing_fields:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing required information for fields: {', '.join(missing_fields)}"
        )
        
    try:
        # Call LLM to generate document
        generated_text = generate_legal_text(req.document_type, req.answers, template)
        
        # Save to SQLite Database
        conn = sqlite3.connect(settings.DATABASE_URL)
        c = conn.cursor()
        c.execute('''
            INSERT INTO documents (document_type, title, answers, generated_text)
            VALUES (?, ?, ?, ?)
        ''', (req.document_type, template["title"], json.dumps(req.answers), generated_text))
        conn.commit()
        doc_id = c.lastrowid
        conn.close()
        
        return {
            "id": doc_id,
            "document_type": req.document_type,
            "title": template["title"],
            "generated_text": generated_text,
            "created_at": datetime.now().isoformat()
        }
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Error during document generation: {e}")
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")

@app.post("/api/download-pdf")
def download_pdf(req: DownloadRequest):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Document text cannot be empty.")
    
    try:
        pdf_stream = pdf_generator.generate_pdf_stream(req.text)
        
        return StreamingResponse(
            pdf_stream,
            media_type="application/pdf",
            headers={
                "Content-Disposition": "attachment; filename=\"legal_document.pdf\"",
                "Access-Control-Expose-Headers": "Content-Disposition"
            }
        )
    except Exception as e:
        logger.error(f"Failed to generate PDF: {e}")
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {str(e)}")

@app.get("/api/history")
def get_history():
    try:
        conn = sqlite3.connect(settings.DATABASE_URL)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        c.execute("SELECT id, document_type, title, created_at FROM documents ORDER BY created_at DESC")
        rows = c.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    except Exception as e:
        logger.error(f"Failed to fetch history: {e}")
        raise HTTPException(status_code=500, detail=f"Could not load history: {str(e)}")

@app.get("/api/history/{doc_id}")
def get_history_detail(doc_id: int):
    try:
        conn = sqlite3.connect(settings.DATABASE_URL)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        c.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        row = c.fetchone()
        conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Document not found in history.")
        
        data = dict(row)
        data["answers"] = json.loads(data["answers"])
        return data
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Failed to fetch document detail: {e}")
        raise HTTPException(status_code=500, detail=f"Could not fetch document details: {str(e)}")

@app.delete("/api/history/{doc_id}")
def delete_history_item(doc_id: int):
    try:
        conn = sqlite3.connect(settings.DATABASE_URL)
        c = conn.cursor()
        c.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
        changes = conn.total_changes
        conn.close()
        if changes == 0:
            raise HTTPException(status_code=404, detail="Document not found.")
        return {"status": "success", "message": "Document deleted from history."}
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.error(f"Failed to delete history item: {e}")
        raise HTTPException(status_code=500, detail=f"Could not delete history item: {str(e)}")

# Mount static files folder
app.mount("/", StaticFiles(directory="static", html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=True)
