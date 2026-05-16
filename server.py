"""
LanDrive Backend  —  FTP Proxy
Runs on Render.com free tier (or Railway)
Bridges your browser to the router's USB FTP server
"""

from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
import ftplib, os, io

app = Flask(__name__)
CORS(app)   # lets the Vercel frontend talk to this server

# ─── All settings come from environment variables (set on Render/Railway) ───
FTP_HOST = os.environ.get('FTP_HOST', '192.168.11.1')  # ← your public IP goes here
FTP_PORT = int(os.environ.get('FTP_PORT', '21'))
FTP_USER = os.environ.get('FTP_USER', 'user')
FTP_PASS = os.environ.get('FTP_PASS', 'Alpha314')
FTP_ROOT = os.environ.get('FTP_ROOT', '/mnt/usb1_1')
PORT     = int(os.environ.get('PORT', '5000'))

# ─── Helper: open an FTP connection ─────────────────────────────────────────
def ftp_open():
    ftp = ftplib.FTP()
    ftp.connect(FTP_HOST, FTP_PORT, timeout=15)
    ftp.login(FTP_USER, FTP_PASS)
    return ftp

# ─── Helper: parse one line from FTP LIST output ────────────────────────────
def parse_line(line, folder):
    try:
        parts = line.split(None, 8)
        if len(parts) < 9:
            return None
        name = parts[8].strip()
        if name in ('.', '..'):
            return None
        is_dir   = line.startswith('d')
        size     = 0 if is_dir else int(parts[4])
        modified = f"{parts[5]} {parts[6]} {parts[7]}"
        ext      = '' if is_dir else name.rsplit('.', 1)[-1].lower()
        path     = folder.rstrip('/') + '/' + name
        return {
            'name':     name,
            'type':     'folder' if is_dir else 'file',
            'size':     size,
            'modified': modified,
            'path':     path,
            'ext':      ext
        }
    except Exception:
        return None

# ─── Format file size ────────────────────────────────────────────────────────
def fmt_size(n):
    for unit in ['B','KB','MB','GB','TB']:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"

# ════════════════════════════════════════════════════════════════════
#  ROUTES
# ════════════════════════════════════════════════════════════════════

# ── Check connection ─────────────────────────────────────────────────────────
@app.route('/api/status')
def status():
    try:
        ftp = ftp_open()
        msg = ftp.getwelcome()
        ftp.quit()
        return jsonify({'ok': True,  'host': FTP_HOST, 'message': msg})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 503

# ── List files in a folder ───────────────────────────────────────────────────
@app.route('/api/files')
def list_files():
    path = request.args.get('path', FTP_ROOT)
    try:
        ftp = ftp_open()
        ftp.cwd(path)
        lines = []
        ftp.retrlines('LIST', lines.append)
        ftp.quit()
        files = [f for f in (parse_line(l, path) for l in lines) if f]
        # Folders first, then alphabetical
        files.sort(key=lambda f: (f['type'] == 'file', f['name'].lower()))
        # Add human-readable size
        for f in files:
            f['size_str'] = fmt_size(f['size']) if f['type'] == 'file' else '—'
        return jsonify({'ok': True, 'files': files, 'path': path})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ── Upload a file ────────────────────────────────────────────────────────────
@app.route('/api/upload', methods=['POST'])
def upload():
    path = request.args.get('path', FTP_ROOT)
    if 'file' not in request.files:
        return jsonify({'ok': False, 'message': 'No file attached'}), 400
    file = request.files['file']
    try:
        ftp = ftp_open()
        ftp.cwd(path)
        ftp.storbinary(f'STOR {file.filename}', file.stream)
        ftp.quit()
        return jsonify({'ok': True, 'message': f'Uploaded {file.filename}'})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ── Download a file ──────────────────────────────────────────────────────────
@app.route('/api/download')
def download():
    path = request.args.get('path')
    if not path:
        return jsonify({'ok': False, 'message': 'No path given'}), 400
    name = path.rsplit('/', 1)[-1]
    try:
        ftp = ftp_open()
        buf = io.BytesIO()
        ftp.retrbinary(f'RETR {path}', buf.write)
        ftp.quit()
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=name)
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ── Delete a file or folder ──────────────────────────────────────────────────
@app.route('/api/delete', methods=['DELETE'])
def delete():
    path   = request.args.get('path')
    is_dir = request.args.get('dir', 'false') == 'true'
    if not path:
        return jsonify({'ok': False, 'message': 'No path given'}), 400
    try:
        ftp = ftp_open()
        ftp.rmd(path) if is_dir else ftp.delete(path)
        ftp.quit()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ── Create a new folder ──────────────────────────────────────────────────────
@app.route('/api/mkdir', methods=['POST'])
def mkdir():
    data = request.get_json() or {}
    path = data.get('path', FTP_ROOT)
    name = data.get('name', '').strip()
    if not name:
        return jsonify({'ok': False, 'message': 'Folder name is empty'}), 400
    try:
        ftp = ftp_open()
        ftp.mkd(path.rstrip('/') + '/' + name)
        ftp.quit()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ── Rename a file or folder ──────────────────────────────────────────────────
@app.route('/api/rename', methods=['POST'])
def rename():
    data     = request.get_json() or {}
    old_path = data.get('old', '').strip()
    new_name = data.get('new', '').strip()
    if not old_path or not new_name:
        return jsonify({'ok': False, 'message': 'Missing old path or new name'}), 400
    parent   = old_path.rsplit('/', 1)[0]
    new_path = parent + '/' + new_name
    try:
        ftp = ftp_open()
        ftp.rename(old_path, new_path)
        ftp.quit()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'message': str(e)}), 500

# ─── Start ───────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    print(f"LanDrive backend starting on port {PORT}")
    print(f"FTP target: {FTP_USER}@{FTP_HOST}:{FTP_PORT}")
    app.run(host='0.0.0.0', port=PORT)
