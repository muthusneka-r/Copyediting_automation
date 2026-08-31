import sys
import os
import uvicorn
import re
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from pydantic import BaseModel, Field
from typing import List, Optional

# Gemini API key is read from the environment — never from the client request
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from journal_engine.language.engine import LanguageEngine
from journal_engine.rules.engine import RuleEngine, RuleResult
from journal_engine.audit_logger import AuditLogger

app = FastAPI(title="Journal Automation Engine API")
logger = AuditLogger()

# Allow CORS for Word Add-in
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class AnalyzeRequest(BaseModel):
    text: str = Field(..., max_length=600_000, description="Document text (max ~600k chars / ~100k words)")
    target_language: str = "uk"
    config: str = "sage_india.json"
    # gemini_api_key is intentionally NOT accepted from the client.
    # It is read from the GEMINI_API_KEY environment variable server-side.

class AnalysisResult(BaseModel):
    rule_id: str
    category: str
    severity: str
    message: str
    original: str
    corrected: Optional[str]
    status: str
    fix_id: Optional[str] = None
    para_index: int

class AuditRequest(BaseModel):
    rule_id: str
    action: str
    original: str
    suggested: str
    applied: str

@app.post("/audit")
def audit_action(request: AuditRequest):
    logger.log_action(
        rule_id=request.rule_id,
        action=request.action,
        original=request.original,
        suggested=request.suggested,
        applied=request.applied
    )
    return {"status": "success"}

@app.post("/analyze", response_model=List[AnalysisResult])
def analyze_text(request: AnalyzeRequest):
    try:
        config_path = os.path.join(os.getcwd(), "configs", request.config)
        lang_config_dir = os.path.join(os.getcwd(), "configs", "language")
        
        # Initialize engines — Gemini key is supplied from the environment, not the client
        from journal_engine.core.rules_db import ProfileDB
        profile_data = ProfileDB.load_profile(request.config)
        lang_engine = LanguageEngine(request.target_language, lang_config_dir, GEMINI_API_KEY or None, profile=profile_data)
        rule_engine = RuleEngine(config_path)
        
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        
        paragraphs = re.split(r'\r\n|\r|\n', request.text)
        dom = DocumentDOM()
        
        for i, p_text in enumerate(paragraphs):
            # We process all paragraphs, even empty ones, so the frontend can map the index back
            run = Run(text=p_text)
            dom.raw_paragraphs.append(Paragraph(
                id=f"p_{i}",
                text=p_text,
                runs=[run],
                source="body",
                docx_para_index=i,
                style_name="Normal"
            ))
            
        _, lang_results, _ = lang_engine.process_document(dom, dry_run=True)
        rule_results = rule_engine.validate_document(dom, dry_run=True, target_language=request.target_language)
        
        all_results = rule_results + lang_results
        
        output = []
        for r in all_results:
            if r.status != "Pass":
                output.append(AnalysisResult(
                    rule_id=r.rule_id,
                    category=r.category or "General",
                    severity=r.severity or "Warning",
                    message=r.message,
                    original=r.original,
                    corrected=r.corrected,
                    status=r.status,
                    fix_id=r.fix_id,
                    para_index=r.para_index
                ))
        return output
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

# ── Static files (Word Add-in) ─────────────────────────────────────────────
# Mounted at root '/' AFTER all API routes so it never shadows them.
# The JSON 404 handler below ensures API misses return JSON, not HTML.
addin_dir = os.path.join(os.getcwd(), "word_addin")
if os.path.isdir(addin_dir):
    app.mount("/", StaticFiles(directory=addin_dir, html=True), name="static")


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: FastAPIHTTPException):
    """Return JSON 404 instead of the static-file handler's HTML 404."""
    return JSONResponse(status_code=404, content={"detail": "Not found", "path": str(request.url.path)})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
