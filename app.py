import hashlib
import json
import mimetypes
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from groq import APIConnectionError, APIStatusError
from werkzeug.utils import secure_filename

from intelligence import analyze, ask, extract, sensitive, TEXT_TYPES
import cloud_client
from submission_checker import STATUS_LABELS, check_submission, compare_versions, extract_requirements

app = Flask(__name__)
app.secret_key = os.urandom(32)
app.config["MAX_CONTENT_LENGTH"] = 24 * 1024 * 1024
DATA = Path(os.getenv("CLOUDVAULT_DATA", app.instance_path))
UPLOADS = DATA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
ALLOWED = TEXT_TYPES | {".png", ".jpg", ".jpeg", ".webp", ".gif"}


@contextmanager
def database():
    db = sqlite3.connect(DATA / "files.db")
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


with database() as db:
    db.execute("""CREATE TABLE IF NOT EXISTS files (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL,
        created TEXT DEFAULT CURRENT_TIMESTAMP, summary TEXT, category TEXT
    )""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(files)")}
    additions = {"summary": "TEXT", "category": "TEXT", "folder": "TEXT DEFAULT ''",
                 "star": "INTEGER DEFAULT 0", "deleted": "INTEGER DEFAULT 0",
                 "digest": "TEXT", "status": "TEXT DEFAULT 'Pending'", "analysis": "TEXT",
                 "chunks": "TEXT", "sensitive": "TEXT", "duration": "REAL"}
    for column, definition in additions.items():
        if column not in columns:
            db.execute(f"ALTER TABLE files ADD COLUMN {column} {definition}")
    db.execute("UPDATE files SET status='Completed' WHERE summary IS NOT NULL AND status='Pending'")
    db.execute("UPDATE files SET status='Failed' WHERE status='Processing'")
    db.execute("CREATE TABLE IF NOT EXISTS activity (message TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    db.execute("CREATE TABLE IF NOT EXISTS history (question TEXT, result TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    db.execute("CREATE TABLE IF NOT EXISTS folders (name TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS submission_checks (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, rubric_id TEXT NOT NULL, rubric_name TEXT NOT NULL,
        previous_id TEXT, evidence_ids TEXT NOT NULL, items TEXT NOT NULL, changes TEXT NOT NULL,
        skipped TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS submission_reviews (
        check_id TEXT NOT NULL, item_index INTEGER NOT NULL, decision TEXT NOT NULL,
        PRIMARY KEY (check_id, item_index)
    )""")


def record(db, file_id, trash=False):
    row = db.execute("SELECT * FROM files WHERE id=? AND deleted=?", (file_id, int(trash))).fetchone()
    if row is None:
        abort(404)
    return row


def log(db, message):
    db.execute("INSERT INTO activity(message) VALUES (?)", (message,))


@app.get("/")
def dashboard():
    with database() as db:
        all_files = db.execute("SELECT * FROM files WHERE deleted=0 ORDER BY created DESC").fetchall()
        trash = db.execute("SELECT * FROM files WHERE deleted=1 ORDER BY created DESC").fetchall()
        activity = db.execute("SELECT * FROM activity ORDER BY rowid DESC LIMIT 10").fetchall()
        folders = db.execute("SELECT name FROM folders ORDER BY name").fetchall()
    query = request.args.get("q", "").strip().lower()
    category = request.args.get("category", "")
    folder = request.args.get("folder", "")
    status = request.args.get("status", "")
    view = request.args.get("view", "files")
    rows = [r for r in all_files if (not query or query in (r["name"] + " " + (r["summary"] or "") + " " + (r["analysis"] or "")).lower())
            and (not category or r["category"] == category) and (not folder or r["folder"] == folder)
            and (not status or r["status"] == status) and (view != "starred" or r["star"])]
    counts = {}
    for r in all_files:
        label = r["category"] or "Unclassified"
        counts[label] = counts.get(label, 0) + 1
    return render_template("index.html", files=rows, trash=trash, folders=folders, categories=counts,
                           total=sum(r["size"] for r in all_files), count=len(all_files),
                           processed=sum(r["status"]=="Completed" for r in all_files),
                           flagged=sum(bool(json.loads(r["sensitive"] or "[]")) for r in all_files),
                           activity=activity, view=view)


@app.post("/upload")
def upload():
    for uploaded in request.files.getlist("file"):
        name = secure_filename(uploaded.filename or "")
        if not name or Path(name).suffix.lower() not in ALLOWED:
            flash("Unsupported file type.")
            continue
        data = uploaded.read(12 * 1024 * 1024 + 1)
        if not data or len(data) > 12 * 1024 * 1024:
            flash(f"{name}: empty or exceeds 12 MB.")
            continue
        digest = hashlib.sha256(data).hexdigest()
        file_id = uuid4().hex
        with database() as db:
            if db.execute("SELECT 1 FROM files WHERE digest=? AND deleted=0", (digest,)).fetchone():
                flash(f"{name}: duplicate file skipped.")
                continue
            destination = UPLOADS / file_id
            try:
                destination.write_bytes(data)
                db.execute("INSERT INTO files(id,name,size,digest) VALUES (?,?,?,?)", (file_id,name,len(data),digest))
                log(db, f"Uploaded {name}")
            except (OSError, sqlite3.Error):
                destination.unlink(missing_ok=True)
                raise
        flash(f"Uploaded {name}.")
    return redirect(url_for("dashboard"), code=303)


@app.get("/files/<file_id>")
def download(file_id):
    with database() as db:
        row = record(db,file_id)
        log(db, f"Downloaded {row['name']}")
    return send_file(UPLOADS / row["id"], as_attachment=True, download_name=row["name"])


@app.get("/files/<file_id>/preview")
def preview(file_id):
    with database() as db:
        row = record(db,file_id)
    suffix = Path(row["name"]).suffix.lower()
    if suffix not in {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".txt", ".csv", ".log"}:
        return redirect(url_for("download",file_id=file_id))
    kind = mimetypes.guess_type(row["name"])[0] or "text/plain"
    response = send_file(UPLOADS / row["id"], mimetype=kind, download_name=row["name"])
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/files/<file_id>/detail")
def detail(file_id):
    with database() as db:
        row = record(db,file_id)
        folders = db.execute("SELECT name FROM folders ORDER BY name").fetchall()
    return render_template("detail.html", file=row, info=json.loads(row["analysis"] or "{}"),
                           sensitive=json.loads(row["sensitive"] or "[]"), folders=folders)


@app.post("/files/<file_id>/manage")
def manage(file_id):
    action = request.form.get("action")
    with database() as db:
        row = record(db,file_id,trash=action=="restore")
        if action == "star":
            db.execute("UPDATE files SET star=1-star WHERE id=?", (file_id,))
        elif action in {"delete","restore"}:
            db.execute("UPDATE files SET deleted=? WHERE id=?", (int(action=="delete"),file_id))
        elif action == "rename":
            name = secure_filename(request.form.get("name",""))
            if not name or Path(name).suffix.lower()!=Path(row["name"]).suffix.lower():
                abort(400)
            db.execute("UPDATE files SET name=? WHERE id=?", (name,file_id))
        elif action == "move":
            folder = request.form.get("folder","")
            if folder and not db.execute("SELECT 1 FROM folders WHERE name=?", (folder,)).fetchone():
                abort(400)
            db.execute("UPDATE files SET folder=? WHERE id=?", (folder,file_id))
        else:
            abort(400)
        log(db, f"{action.title()} · {row['name']}")
    return redirect(url_for("dashboard"),code=303)


@app.post("/folders")
def folder():
    name = request.form.get("name","").strip()[:60]
    if name:
        with database() as db:
            db.execute("INSERT OR IGNORE INTO folders(name) VALUES (?)",(name,))
    return redirect(url_for("dashboard"),code=303)


def index_file(row):
    return json.loads(row["chunks"]) if row["chunks"] else extract(row["name"], (UPLOADS / row["id"]).read_bytes())


def document_passages(row):
    return [dict(chunk, file_id=row["id"], name=row["name"]) for chunk in index_file(row)]


def groq_failure(error):
    if error.status_code == 429:
        return "Groq's rate limit was reached. Wait briefly, then retry with fewer files or a shorter rubric."
    if error.status_code in {401, 403}:
        return "Groq rejected the request. Check your API key and model permissions."
    return f"Groq returned HTTP {error.status_code}. Try again with a smaller selection."


@app.post("/files/<file_id>/summarize")
def summarize(file_id):
    with database() as db:
        row = record(db,file_id)
        db.execute("UPDATE files SET status='Processing' WHERE id=?", (file_id,))
    start = time.monotonic()
    try:
        chunks = index_file(row)
        flags = sensitive(chunks)
        with database() as db:
            db.execute("UPDATE files SET chunks=?,sensitive=? WHERE id=?", (json.dumps(chunks), json.dumps(flags), file_id))
        style = request.form.get("style","short")
        if style not in {"short","detailed","bullet-point"}:
            style = "short"
        if request.form.get("consent") != "yes":
            raise ValueError("Review the document and authorize sending excerpts to Groq.")
        result = analyze(chunks,style)
        with database() as db:
            db.execute("UPDATE files SET summary=?,category=?,analysis=?,status='Completed',duration=? WHERE id=?",
                       (result["summary"],result["category"],json.dumps(result),time.monotonic()-start,file_id))
            log(db,f"Analyzed {row['name']}")
        flash("Document analysis saved.")
    except Exception as error:
        app.logger.warning("Analysis failed: %s",type(error).__name__)
        with database() as db:
            db.execute("UPDATE files SET status='Failed' WHERE id=?", (file_id,))
            log(db,f"Analysis failed · {row['name']}")
        flash(str(error) if isinstance(error,ValueError) else "Analysis failed. Check the PDF, Groq permissions or rate limit.")
    return redirect(url_for("detail",file_id=file_id),code=303)


@app.route("/assistant",methods=["GET","POST"])
def assistant():
    result = None
    question = ""
    style = "verified"
    chosen = {request.args.get("id", "")}
    skipped = []
    with database() as db:
        files = [
            row for row in db.execute("SELECT * FROM files WHERE deleted=0 ORDER BY name")
            if Path(row["name"]).suffix.lower() in TEXT_TYPES
        ]
        history = [
            dict(row, result=json.loads(row["result"]))
            for row in db.execute("SELECT * FROM history ORDER BY rowid DESC LIMIT 10")
        ]
    if request.method=="POST":
        question = request.form.get("question", "").strip()[:1000]
        chosen = set(request.form.getlist("ids"))
        requested_style = request.form.get("style", "detailed")
        style = requested_style if requested_style in {"quick", "detailed", "verified"} else "verified"
        selected_files = [row for row in files if row["id"] in chosen]
        chunks = []
        try:
            if not question or not selected_files:
                raise ValueError("Select a document and enter a question.")
            if len(selected_files) > 15:
                raise ValueError("Choose up to 15 documents for each question.")
            if request.form.get("consent") != "yes":
                raise ValueError("Review the documents and authorize sending excerpts to Groq.")
            for row in selected_files:
                try:
                    chunks.extend(document_passages(row))
                except Exception as error:
                    app.logger.warning("Could not read selected document %s: %s", row["id"], type(error).__name__)
                    skipped.append(row["name"])
            if not chunks:
                raise ValueError("No readable text was found. Try a text-based PDF, DOCX, TXT, CSV or LOG file.")
            result = ask(question, chunks, style=style)
            result["documents_selected"] = len(selected_files)
            with database() as db:
                db.execute("INSERT INTO history(question,result) VALUES (?,?)", (question, json.dumps(result)))
                log(db, "Asked document assistant")
        except APIStatusError as error:
            flash(groq_failure(error))
        except APIConnectionError:
            flash("Could not reach Groq. Check your connection and try again.")
        except (ValueError, TypeError, KeyError, IndexError) as error:
            flash(str(error) if isinstance(error, ValueError) else "Groq returned an unusable answer. Try again.")
    return render_template(
        "assistant.html", files=files, result=result, history=history, chosen=chosen,
        question=question, style=style, skipped=skipped,
    )


@app.route("/submissions", methods=["GET", "POST"])
def submissions():
    check_id = request.form.get("previous_id") if request.method == "POST" else request.args.get("check")
    with database() as db:
        files = db.execute("SELECT id, name, chunks FROM files WHERE deleted=0 ORDER BY name").fetchall()
        history = db.execute("SELECT id, title, rubric_name, created FROM submission_checks ORDER BY rowid DESC LIMIT 20").fetchall()
        current = db.execute("SELECT * FROM submission_checks WHERE id=?", (check_id,)).fetchone() if check_id else None
        if check_id and current is None:
            abort(404)
        reviews = dict(db.execute("SELECT item_index, decision FROM submission_reviews WHERE check_id=?", (check_id,)).fetchall())

    items = json.loads(current["items"]) if current else []
    chosen = set(json.loads(current["evidence_ids"])) if current else set()
    rubric_id = current["rubric_id"] if current else ""
    title = current["title"] if current else ""
    rubrics = [row for row in files if Path(row["name"]).suffix.lower() in TEXT_TYPES]
    if request.method == "POST":
        chosen = set(request.form.getlist("evidence"))
        rubric_id = request.form.get("rubric", "")
        title = request.form.get("title", "").strip()[:100]
        try:
            if request.form.get("consent") != "yes":
                raise ValueError("Authorize sending rubric text and evidence excerpts to Groq first.")
            rubric = next((row for row in rubrics if row["id"] == rubric_id), None)
            if not rubric:
                raise ValueError("Choose the active rubric or lab instructions.")
            if rubric_id in chosen:
                raise ValueError("Select separate evidence files. The rubric provides the requirements.")
            evidence_rows = [row for row in files if row["id"] in chosen]
            if not 1 <= len(evidence_rows) <= 15 or len(chosen) != len(evidence_rows):
                raise ValueError("Choose 1 to 15 available evidence files.")
            if current and current["rubric_id"] == rubric_id:
                requirements = [{"text": item["text"], "rubric": item["rubric"]} for item in items]
            else:
                try:
                    rubric_passages = document_passages(rubric)
                except Exception:
                    raise ValueError("Could not read the rubric. Choose a file with selectable text.") from None
                requirements = extract_requirements(rubric_passages)
            skipped = []
            passages = []
            for row in evidence_rows:
                try:
                    passages.extend(document_passages(row))
                except Exception:
                    skipped.append(row["name"])
            updated_items = check_submission(requirements, passages, unreadable=bool(skipped))
            unchanged, changes = compare_versions(items, updated_items) if current else ({}, [])
            new_id = uuid4().hex
            with database() as db:
                db.execute(
                    """INSERT INTO submission_checks
                    (id,title,rubric_id,rubric_name,previous_id,evidence_ids,items,changes,skipped)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (new_id, title or rubric["name"], rubric_id, rubric["name"], check_id,
                     json.dumps(sorted(chosen)), json.dumps(updated_items), json.dumps(changes), json.dumps(skipped)),
                )
                if current and set(json.loads(current["evidence_ids"])) == chosen:
                    previous_reviews = dict(db.execute(
                        "SELECT item_index, decision FROM submission_reviews WHERE check_id=?", (check_id,)
                    ).fetchall())
                    db.executemany(
                        "INSERT INTO submission_reviews(check_id,item_index,decision) VALUES (?,?,?)",
                        [(new_id, new, previous_reviews[old])
                         for new, old in unchanged.items() if old in previous_reviews],
                    )
                log(db, "Checked a submission")
            return redirect(url_for("submissions", check=new_id), code=303)
        except APIStatusError as error:
            flash(groq_failure(error))
        except APIConnectionError:
            flash("Could not reach Groq. Check your connection and try again.")
        except (ValueError, TypeError, KeyError, IndexError) as error:
            flash(str(error) if isinstance(error, ValueError) else "Groq returned an unusable check. Try a shorter rubric.")

    return render_template(
        "submissions.html", files=files, rubrics=rubrics, history=history, current=current, items=items,
        reviews=reviews, chosen=chosen, rubric_id=rubric_id, title=title, labels=STATUS_LABELS,
        changes=json.loads(current["changes"]) if current else [],
        skipped=json.loads(current["skipped"]) if current else [],
    )


@app.post("/submissions/<check_id>/review/<int:item_index>")
def review_submission(check_id, item_index):
    decision = request.form.get("decision")
    if decision not in {"confirmed", "followup", "reset"}:
        abort(400)
    with database() as db:
        row = db.execute("SELECT items FROM submission_checks WHERE id=?", (check_id,)).fetchone()
        if not row or item_index >= len(json.loads(row["items"])):
            abort(404)
        if decision == "reset":
            db.execute("DELETE FROM submission_reviews WHERE check_id=? AND item_index=?", (check_id, item_index))
        else:
            db.execute(
                """INSERT INTO submission_reviews(check_id,item_index,decision) VALUES (?,?,?)
                ON CONFLICT(check_id,item_index) DO UPDATE SET decision=excluded.decision""",
                (check_id, item_index, decision),
            )
    return redirect(url_for("submissions", check=check_id, _anchor=f"requirement-{item_index}"), code=303)


@app.route("/cloud", methods=["GET", "POST"])
def cloud():
    configured = bool(os.getenv("CLOUDVAULT_API_URL"))
    files = []
    if configured:
        try:
            if request.method == "POST":
                uploaded = request.files.get("file")
                name = secure_filename(uploaded.filename or "") if uploaded else ""
                if not name or Path(name).suffix.lower() not in ALLOWED - {".log"}:
                    raise ValueError("Choose a supported file.")
                data = uploaded.read(12 * 1024 * 1024 + 1)
                if not data or len(data) > 12 * 1024 * 1024:
                    raise ValueError("Use a file of 1 byte to 12 MB.")
                cloud_client.upload(name, data, request.form.get("consent") == "yes")
                flash("Uploaded to S3. Refresh to see Lambda processing status.")
                return redirect(url_for("cloud"), code=303)
            files = cloud_client.call("GET", "/files")["files"]
        except Exception as error:
            app.logger.warning("Cloud API failed: %s", type(error).__name__)
            flash(str(error) if isinstance(error, ValueError) else "Cloud API unavailable. Check AWS credentials, region, and deployment.")
    return render_template("cloud.html", configured=configured, files=files)


@app.get("/cloud/<file_id>/share")
def cloud_share(file_id):
    if not os.getenv("CLOUDVAULT_API_URL"):
        abort(404)
    try:
        result = cloud_client.call("GET", "/files/" + file_id + "/download")
        return render_template("share.html", url=result["url"], name=result["name"])
    except Exception:
        flash("Could not create a temporary link.")
        return redirect(url_for("cloud"), code=303)


if __name__=="__main__":
    app.run(host="127.0.0.1",port=5000)
