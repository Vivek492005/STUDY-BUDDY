"""
BERT Matcher - Semantic job matching using sentence-transformers.
Uses all-MiniLM-L6-v2 model for fast, accurate semantic similarity.

Batch D (2026-12-12): the old data/jobs.csv corpus was fictional US
postings (invented companies/salaries/dates) and has been deleted.
Until a verified openings feed exists, matching honestly returns no
listings instead of fabricated ones.
"""

# Lazy load to avoid slow startup
_model = None
_jobs_data = None
_job_embeddings = None


def _get_model():
    """Lazy-load the sentence transformer model."""
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer
            print("Loading BERT model (all-MiniLM-L6-v2)... This may take a moment on first run.")
            _model = SentenceTransformer('all-MiniLM-L6-v2')
            print("BERT model loaded successfully!")
        except ImportError:
            print("Warning: sentence-transformers not installed. Using fallback keyword matching.")
            _model = "FALLBACK"
        except Exception as e:
            print(f"Warning: Could not load BERT model: {e}. Using fallback.")
            _model = "FALLBACK"
    return _model


def _load_jobs():
    """No verified openings dataset exists (fictional jobs.csv deleted
    in Batch D), so there is nothing honest to match against."""
    return []


def _keyword_match_score(resume_skills, job_skills_str):
    """Fallback keyword-based matching when BERT is unavailable."""
    resume_skills_lower = {s.lower() for s in resume_skills}
    job_skills = {s.strip().lower() for s in job_skills_str.split(',')}

    if not job_skills:
        return 0.0

    matches = resume_skills_lower.intersection(job_skills)
    return len(matches) / len(job_skills)


def match_jobs(resume_text, resume_skills, top_k=10):
    """Match resume against job descriptions.

    Returns [] until a verified openings feed exists: the previous
    corpus (data/jobs.csv) was fictional US postings and was deleted
    in Batch D (2026-12-12). Showing invented companies, salaries and
    "posted 2 days ago" dates as recommendations was the worst
    honesty breach in the product; an honest empty list is the fix.
    The semantic/keyword scorers above stay for when real, verified
    listings data lands.
    """
    if not _load_jobs():
        return []
    return []
