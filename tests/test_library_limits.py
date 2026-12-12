"""Per-user research library cap: 50 docs + 5,000,000 chars.

Founder-approved 2026-12-12. Covers every StudyDoc creation path:
upload (/study/api/upload), two-step PDF import
(/api/study/import/pdf) and one-click full import
(/api/study/import/full, shared _fetch_pdf_into_library).
"""
import io
import os

from tests.conftest import login, make_pdf_bytes, register  # noqa: F401

from unified_app import StudyDoc, User, db


def _authed(client, email="aarav@example.com"):
    register(client, email=email)
    login(client, email=email)


def _user_id(app, email="aarav@example.com"):
    with app.app_context():
        return User.query.filter_by(email=email).first().id


def _seed_docs(app, user_id, n, char_count=10):
    with app.app_context():
        for i in range(n):
            db.session.add(StudyDoc(
                user_id=user_id, title=f"Seed {i}", source="upload",
                num_pages=1, num_chunks=1, char_count=char_count,
                data={"chunks": [{"page": 1, "index": 0, "text": "x"}]}))
        db.session.commit()


def _doc_count(app, user_id):
    with app.app_context():
        return StudyDoc.query.filter_by(user_id=user_id).count()


def _upload(client):
    data = {"file": (io.BytesIO(make_pdf_bytes(
        ["The mitochondria is the powerhouse of the cell."])), "notes.pdf")}
    return client.post("/study/api/upload", data=data,
                       content_type="multipart/form-data")


def _fake_download(url, dest):
    with open(dest, "wb") as fh:
        fh.write(make_pdf_bytes(["Imported paper body text here."]))
    return True


# ---------- upload path ----------

def test_upload_boundary_49_to_50_ok_51st_rejected(client, app):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 49)
    resp = _upload(client)
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert _doc_count(app, uid) == 50
    resp = _upload(client)
    assert resp.status_code == 413
    assert "Library limit reached (50 documents / 5,000,000 characters)" \
        in resp.get_json()["error"]
    assert "Delete an old document" in resp.get_json()["error"]
    assert _doc_count(app, uid) == 50  # no partial write


def test_upload_char_cap_already_full(client, app):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 1, char_count=5_000_000)
    resp = _upload(client)
    assert resp.status_code == 413
    assert "Library limit reached" in resp.get_json()["error"]
    assert _doc_count(app, uid) == 1


def test_upload_char_cap_incoming_doc_pushes_over(client, app):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 1, char_count=4_999_999)
    resp = _upload(client)  # small PDF, but >1 char of text
    assert resp.status_code == 413
    assert "Library limit reached" in resp.get_json()["error"]
    assert _doc_count(app, uid) == 1  # rejected doc not stored


def test_upload_deletes_original_pdf_after_parse(client, app):
    _authed(client)
    resp = _upload(client)
    assert resp.status_code == 200
    with app.app_context():
        doc = db.session.get(StudyDoc, resp.get_json()["doc"]["id"])
        path = os.path.join(app.config["UPLOAD_FOLDER"],
                            doc.stored_filename)
    assert not os.path.exists(path)


def test_cap_is_per_user(client, app):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 50)
    assert _upload(client).status_code == 413
    client.post("/logout")
    _authed(client, email="second@example.com")
    assert _upload(client).status_code == 200


def test_env_override_doc_cap(client, app, monkeypatch):
    monkeypatch.setenv("LIBRARY_MAX_DOCS", "2")
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 2)
    resp = _upload(client)
    assert resp.status_code == 413
    assert "(2 documents" in resp.get_json()["error"]


# ---------- import paths ----------

def test_import_pdf_doc_cap_rejected_before_download(client, app, monkeypatch):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 50)
    called = []
    monkeypatch.setattr(
        "studybuddy.research_routes.arxiv_download_pdf",
        lambda *a, **k: called.append(True) or True)
    resp = client.post("/api/study/import/pdf", json={
        "pdf_url": "https://arxiv.org/pdf/1706.03762",
        "title": "Attention", "arxiv_id": "1706.03762"})
    assert resp.status_code == 413
    assert "Library limit reached" in resp.get_json()["error"]
    assert called == []  # cap checked before downloading
    assert _doc_count(app, uid) == 50


def test_import_pdf_char_cap_rejected_no_partial(client, app, monkeypatch):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 1, char_count=4_999_999)
    monkeypatch.setattr("studybuddy.research_routes.arxiv_download_pdf",
                        _fake_download)
    resp = client.post("/api/study/import/pdf", json={
        "pdf_url": "https://arxiv.org/pdf/1706.03762",
        "title": "Attention", "arxiv_id": "1706.03762"})
    assert resp.status_code == 413
    assert "Library limit reached" in resp.get_json()["error"]
    assert _doc_count(app, uid) == 1


def test_import_pdf_success_deletes_downloaded_pdf(client, app, monkeypatch):
    _authed(client)
    monkeypatch.setattr("studybuddy.research_routes.arxiv_download_pdf",
                        _fake_download)
    resp = client.post("/api/study/import/pdf", json={
        "pdf_url": "https://arxiv.org/pdf/1706.03762",
        "title": "Attention", "arxiv_id": "1706.03762"})
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    with app.app_context():
        doc = db.session.get(StudyDoc, resp.get_json()["doc"]["id"])
        path = os.path.join(app.config["UPLOAD_FOLDER"],
                            doc.stored_filename)
    assert not os.path.exists(path)


def test_full_import_at_cap_doc_null_with_limit_error(client, app, monkeypatch):
    _authed(client)
    uid = _user_id(app)
    _seed_docs(app, uid, 50)
    monkeypatch.setattr("studybuddy.research_routes.fetch_arxiv", lambda *a, **k: {
        "title": "Attention Is All You Need", "authors": ["Ashish Vaswani"],
        "abstract": "Transformers.", "year": 2017, "venue": "NeurIPS",
        "doi": None, "arxiv_id": "1706.03762",
        "pdf_url": "https://arxiv.org/pdf/1706.03762",
        "openalex_id": None, "source": "arxiv",
        "is_retracted": False, "oa_version": None, "fetched_at": None})
    monkeypatch.setattr("studybuddy.research_routes.arxiv_download_pdf",
                        _fake_download)
    resp = client.post("/api/study/import/full",
                       json={"arxiv_id": "1706.03762"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["doc"] is None
    assert "Library limit reached" in body["doc_error"]
    assert _doc_count(app, uid) == 50
