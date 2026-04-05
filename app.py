import os
import json
import sqlite3
import tempfile
import threading
import queue
import re
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS
import anthropic
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__, static_folder='static')
CORS(app)

# ── Config ─────────────────────────────────────────────────────────────────
DB_PATH = 'database/meetings.db'
WHISPER_MODEL_SIZE = os.getenv('WHISPER_MODEL', 'base')

Path('database').mkdir(exist_ok=True)
Path('temp_audio').mkdir(exist_ok=True)

# ── Database ────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS meetings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT    NOT NULL DEFAULT 'Untitled Meeting',
            date        TEXT    NOT NULL,
            start_time  TEXT    NOT NULL,
            end_time    TEXT,
            participants TEXT   DEFAULT '[]',
            transcript  TEXT    DEFAULT '',
            minutes     TEXT,
            email_draft TEXT,
            status      TEXT    DEFAULT 'active',
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS action_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id  INTEGER NOT NULL,
            description TEXT    NOT NULL,
            owner       TEXT    DEFAULT 'TBD',
            due_date    TEXT,
            priority    TEXT    DEFAULT 'medium',
            status      TEXT    DEFAULT 'pending',
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (meeting_id) REFERENCES meetings(id)
        );

        CREATE TABLE IF NOT EXISTS transcript_segments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id  INTEGER NOT NULL,
            speaker     TEXT    DEFAULT 'Unknown',
            text        TEXT    NOT NULL,
            timestamp   TEXT    NOT NULL,
            FOREIGN KEY (meeting_id) REFERENCES meetings(id)
        );
    ''')
    conn.commit()
    conn.close()

init_db()

# ── Whisper (lazy-loaded) ───────────────────────────────────────────────────
_whisper_model = None
_whisper_type  = None
_whisper_lock  = threading.Lock()

def get_whisper_model():
    global _whisper_model, _whisper_type
    with _whisper_lock:
        if _whisper_model is None:
            try:
                from faster_whisper import WhisperModel
                _whisper_model = WhisperModel(WHISPER_MODEL_SIZE, device='cpu', compute_type='int8')
                _whisper_type  = 'faster'
                print(f'✓ Loaded faster-whisper ({WHISPER_MODEL_SIZE})')
            except ImportError:
                import whisper as _w
                _whisper_model = _w.load_model(WHISPER_MODEL_SIZE)
                _whisper_type  = 'openai'
                print(f'✓ Loaded openai-whisper ({WHISPER_MODEL_SIZE})')
    return _whisper_model, _whisper_type

def transcribe_file(path):
    model, kind = get_whisper_model()
    if kind == 'faster':
        segs, _ = model.transcribe(path, language='en')
        return ' '.join(s.text.strip() for s in segs).strip()
    result = model.transcribe(path)
    return result['text'].strip()

# ── SSE queues ──────────────────────────────────────────────────────────────
_sse_queues = {}   # meeting_id → list[Queue]
_sse_lock   = threading.Lock()

def _notify(meeting_id, event):
    with _sse_lock:
        for q in _sse_queues.get(meeting_id, []):
            q.put(event)

# ── Helpers ─────────────────────────────────────────────────────────────────
def _parse_participants(raw):
    try:
        return json.loads(raw or '[]')
    except Exception:
        return []

# ══════════════════════════════════════════════════════════════════════════════
# Routes — Static
# ══════════════════════════════════════════════════════════════════════════════
@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@app.route('/static/<path:filename>')
def static_files(filename):
    return send_from_directory('static', filename)

# ══════════════════════════════════════════════════════════════════════════════
# Routes — Meetings
# ══════════════════════════════════════════════════════════════════════════════
@app.route('/api/meetings', methods=['GET'])
def list_meetings():
    conn = get_db()
    rows = conn.execute('SELECT * FROM meetings ORDER BY created_at DESC').fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d['participants'] = _parse_participants(d['participants'])
        out.append(d)
    return jsonify(out)


@app.route('/api/meetings', methods=['POST'])
def create_meeting():
    data = request.json or {}
    now  = datetime.now()
    title = data.get('title') or f'Meeting {now.strftime("%b %d, %Y %H:%M")}'
    conn = get_db()
    cur  = conn.execute(
        "INSERT INTO meetings (title, date, start_time, participants, status) VALUES (?,?,?,?,'active')",
        (title, now.strftime('%Y-%m-%d'), now.strftime('%H:%M:%S'),
         json.dumps(data.get('participants', [])))
    )
    mid = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'id': mid, 'title': title, 'status': 'active',
                    'date': now.strftime('%Y-%m-%d'),
                    'start_time': now.strftime('%H:%M:%S')})


@app.route('/api/meetings/<int:mid>', methods=['GET'])
def get_meeting(mid):
    conn = get_db()
    m = conn.execute('SELECT * FROM meetings WHERE id=?', (mid,)).fetchone()
    if not m:
        conn.close()
        return jsonify({'error': 'Not found'}), 404
    segs = conn.execute(
        'SELECT * FROM transcript_segments WHERE meeting_id=? ORDER BY id', (mid,)
    ).fetchall()
    items = conn.execute(
        'SELECT * FROM action_items WHERE meeting_id=? ORDER BY created_at', (mid,)
    ).fetchall()
    conn.close()
    out = dict(m)
    out['participants'] = _parse_participants(out['participants'])
    if out.get('minutes'):
        try:
            out['minutes'] = json.loads(out['minutes'])
        except Exception:
            pass
    out['segments']     = [dict(s) for s in segs]
    out['action_items'] = [dict(a) for a in items]
    return jsonify(out)


@app.route('/api/meetings/<int:mid>', methods=['PUT'])
def update_meeting(mid):
    data = request.json or {}
    if 'participants' in data and isinstance(data['participants'], list):
        data['participants'] = json.dumps(data['participants'])
    if not data:
        return jsonify({'error': 'No data'}), 400
    conn = get_db()
    fields = ', '.join(f'{k}=?' for k in data)
    conn.execute(f'UPDATE meetings SET {fields} WHERE id=?', [*data.values(), mid])
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/meetings/<int:mid>/stop', methods=['POST'])
def stop_meeting(mid):
    now = datetime.now()
    conn = get_db()
    conn.execute(
        "UPDATE meetings SET status='completed', end_time=? WHERE id=?",
        (now.strftime('%H:%M:%S'), mid)
    )
    conn.commit()
    conn.close()
    _notify(mid, {'type': 'meeting_stopped'})
    return jsonify({'success': True})


# ── Transcription ────────────────────────────────────────────────────────────
@app.route('/api/meetings/<int:mid>/transcribe', methods=['POST'])
def transcribe(mid):
    if 'audio' not in request.files:
        return jsonify({'error': 'No audio'}), 400

    f       = request.files['audio']
    speaker = request.form.get('speaker', 'Unknown')

    # Choose extension from MIME type
    mime = f.mimetype or ''
    ext  = '.webm'
    if 'mp4' in mime:  ext = '.mp4'
    elif 'wav' in mime: ext = '.wav'
    elif 'ogg' in mime: ext = '.ogg'

    tmp_fd, tmp_path = tempfile.mkstemp(suffix=ext, dir='temp_audio')
    os.close(tmp_fd)
    try:
        f.save(tmp_path)
        if os.path.getsize(tmp_path) < 1000:
            return jsonify({'text': '', 'success': True})

        text = transcribe_file(tmp_path)
        if not text or len(text.strip()) < 2:
            return jsonify({'text': '', 'success': True})

        ts = datetime.now().strftime('%H:%M:%S')
        conn = get_db()
        conn.execute(
            'INSERT INTO transcript_segments (meeting_id,speaker,text,timestamp) VALUES (?,?,?,?)',
            (mid, speaker, text, ts)
        )
        conn.execute(
            'UPDATE meetings SET transcript = transcript || ? WHERE id=?',
            (f'\n[{ts}] {speaker}: {text}', mid)
        )
        conn.commit()
        conn.close()

        _notify(mid, {'type': 'transcript', 'speaker': speaker, 'text': text, 'timestamp': ts})
        return jsonify({'text': text, 'speaker': speaker, 'timestamp': ts, 'success': True})

    except Exception as e:
        return jsonify({'error': str(e), 'text': ''}), 500
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ── Generate Minutes ─────────────────────────────────────────────────────────
@app.route('/api/meetings/<int:mid>/generate-minutes', methods=['POST'])
def generate_minutes(mid):
    conn = get_db()
    m = conn.execute('SELECT * FROM meetings WHERE id=?', (mid,)).fetchone()
    if not m:
        conn.close()
        return jsonify({'error': 'Meeting not found'}), 404

    m            = dict(m)
    participants = _parse_participants(m.get('participants', '[]'))
    transcript   = (m.get('transcript') or '').strip()

    if not transcript:
        conn.close()
        return jsonify({'error': 'No transcript — record the meeting first.'}), 400

    api_key = os.getenv('ANTHROPIC_API_KEY')
    if not api_key:
        conn.close()
        return jsonify({'error': 'ANTHROPIC_API_KEY not set in .env'}), 500

    client = anthropic.Anthropic(api_key=api_key)

    prompt = f"""You are a professional meeting minutes writer and executive assistant.

Analyze the transcript below and return a single valid JSON object — no markdown fences, no commentary before or after.

Meeting Details
───────────────
Title      : {m['title']}
Date       : {m['date']}
Start      : {m['start_time']}
End        : {m.get('end_time') or 'N/A'}
Known attendees: {', '.join(participants) or 'Identify from transcript'}

Transcript
──────────
{transcript}

Return exactly this JSON structure:
{{
  "minutes": {{
    "title"           : "Meeting Minutes – {m['title']}",
    "date"            : "{m['date']}",
    "start_time"      : "{m['start_time']}",
    "end_time"        : "{m.get('end_time') or 'N/A'}",
    "attendees"       : ["..."],
    "agenda_summary"  : "2-3 sentence overview",
    "discussion_points": [
      {{"topic":"...", "summary":"...", "decisions":["..."]}}
    ],
    "key_decisions"   : ["..."],
    "action_items"    : [
      {{"description":"...", "owner":"...", "due_date":"...", "priority":"high|medium|low"}}
    ],
    "next_meeting"    : "...",
    "additional_notes": "..."
  }},
  "email_draft": "Full plain-text email. First line: SUBJECT: Meeting Minutes – {m['title']} ({m['date']}). Then blank line. Then body with sections: Attendees, Key Discussion Points, Decisions Made, Action Items (owner + due date), Next Steps. Close professionally.",
  "participants_identified": ["everyone mentioned in transcript"]
}}"""

    try:
        resp = client.messages.create(
            model     = 'claude-opus-4-6',
            max_tokens= 4096,
            thinking  = {'type': 'adaptive'},
            messages  = [{'role': 'user', 'content': prompt}]
        )

        # Extract last text block (after any thinking block)
        text_blocks = [b for b in resp.content if b.type == 'text']
        if not text_blocks:
            raise ValueError('No text in Claude response')
        raw = text_blocks[-1].text

        # Strip optional markdown fences
        raw = re.sub(r'^```(?:json)?\s*', '', raw.strip())
        raw = re.sub(r'\s*```$', '', raw)

        result       = json.loads(raw)
        minutes_data = result['minutes']
        email_draft  = result.get('email_draft', '')
        id_parts     = result.get('participants_identified', [])

        all_participants = list(dict.fromkeys(participants + id_parts))

        # Persist — clear old auto-items first to allow regeneration
        conn.execute('DELETE FROM action_items WHERE meeting_id=?', (mid,))
        for item in minutes_data.get('action_items', []):
            conn.execute(
                'INSERT INTO action_items (meeting_id,description,owner,due_date,priority) VALUES (?,?,?,?,?)',
                (mid, item['description'], item.get('owner','TBD'),
                 item.get('due_date',''), item.get('priority','medium'))
            )
        conn.execute(
            'UPDATE meetings SET minutes=?, email_draft=?, participants=? WHERE id=?',
            (json.dumps(minutes_data), email_draft, json.dumps(all_participants), mid)
        )
        conn.commit()

        db_items = conn.execute(
            'SELECT * FROM action_items WHERE meeting_id=?', (mid,)
        ).fetchall()
        conn.close()

        return jsonify({
            'success'     : True,
            'minutes'     : minutes_data,
            'email_draft' : email_draft,
            'participants': all_participants,
            'action_items': [dict(a) for a in db_items]
        })

    except json.JSONDecodeError as e:
        conn.close()
        return jsonify({'error': f'JSON parse error: {e}'}), 500
    except anthropic.APIError as e:
        conn.close()
        return jsonify({'error': f'Claude API error: {e}'}), 500
    except Exception as e:
        conn.close()
        return jsonify({'error': str(e)}), 500


# ── SSE stream ───────────────────────────────────────────────────────────────
@app.route('/api/meetings/<int:mid>/stream')
def stream_meeting(mid):
    def generate():
        q = queue.Queue()
        with _sse_lock:
            _sse_queues.setdefault(mid, []).append(q)
        try:
            yield f"data: {json.dumps({'type':'connected','meeting_id':mid})}\n\n"
            while True:
                try:
                    ev = q.get(timeout=25)
                    yield f"data: {json.dumps(ev)}\n\n"
                    if ev.get('type') == 'meeting_stopped':
                        break
                except queue.Empty:
                    yield "data: {\"type\":\"ping\"}\n\n"
        finally:
            with _sse_lock:
                try:
                    _sse_queues.get(mid, []).remove(q)
                except ValueError:
                    pass

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control':'no-cache',
                             'X-Accel-Buffering':'no',
                             'Connection':'keep-alive'})


# ══════════════════════════════════════════════════════════════════════════════
# Routes — Action Items
# ══════════════════════════════════════════════════════════════════════════════
@app.route('/api/action-items', methods=['GET'])
def list_action_items():
    conn  = get_db()
    rows  = conn.execute('''
        SELECT ai.*, m.title AS meeting_title, m.date AS meeting_date
        FROM action_items ai
        JOIN meetings m ON ai.meeting_id = m.id
        ORDER BY
            CASE ai.status   WHEN 'pending' THEN 1 WHEN 'in-progress' THEN 2 ELSE 3 END,
            CASE ai.priority WHEN 'high'    THEN 1 WHEN 'medium'      THEN 2 ELSE 3 END,
            ai.created_at DESC
    ''').fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/action-items', methods=['POST'])
def create_action_item():
    data = request.json or {}
    if not data.get('description'):
        return jsonify({'error': 'description required'}), 400
    if not data.get('meeting_id'):
        return jsonify({'error': 'meeting_id required'}), 400
    conn = get_db()
    cur  = conn.execute(
        'INSERT INTO action_items (meeting_id,description,owner,due_date,priority,status) VALUES (?,?,?,?,?,?)',
        (data['meeting_id'], data['description'],
         data.get('owner','TBD'), data.get('due_date',''),
         data.get('priority','medium'), 'pending')
    )
    row = conn.execute('SELECT * FROM action_items WHERE id=?', (cur.lastrowid,)).fetchone()
    conn.commit()
    conn.close()
    return jsonify(dict(row)), 201


@app.route('/api/action-items/<int:iid>', methods=['PUT'])
def update_action_item(iid):
    data = request.json or {}
    if not data:
        return jsonify({'error': 'No data'}), 400
    conn = get_db()
    fields = ', '.join(f'{k}=?' for k in data)
    conn.execute(f'UPDATE action_items SET {fields} WHERE id=?', [*data.values(), iid])
    row = conn.execute('SELECT * FROM action_items WHERE id=?', (iid,)).fetchone()
    conn.commit()
    conn.close()
    return jsonify(dict(row))


@app.route('/api/action-items/<int:iid>', methods=['DELETE'])
def delete_action_item(iid):
    conn = get_db()
    conn.execute('DELETE FROM action_items WHERE id=?', (iid,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})


# ══════════════════════════════════════════════════════════════════════════════
# Routes — Status
# ══════════════════════════════════════════════════════════════════════════════
@app.route('/api/status')
def status():
    api_ok  = bool(os.getenv('ANTHROPIC_API_KEY'))
    w_avail = False
    w_type  = None
    try:
        from faster_whisper import WhisperModel  # noqa
        w_avail, w_type = True, 'faster-whisper'
    except ImportError:
        try:
            import whisper  # noqa
            w_avail, w_type = True, 'openai-whisper'
        except ImportError:
            pass
    return jsonify({'status':'ok', 'api_key_configured': api_ok,
                    'whisper_available': w_avail, 'whisper_type': w_type,
                    'whisper_model': WHISPER_MODEL_SIZE})


# ══════════════════════════════════════════════════════════════════════════════
if __name__ == '__main__':
    port = int(os.getenv('PORT', 5000))
    print(f'\n  Meeting Notes Tracker')
    print(f'  {"─"*38}')
    print(f'  Open → http://localhost:{port}')
    print(f'  {"─"*38}\n')
    app.run(debug=False, port=port, threaded=True)
