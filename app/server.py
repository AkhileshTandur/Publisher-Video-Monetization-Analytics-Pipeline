from flask import Flask, jsonify, send_file
from app.pipeline import ROOT, pg, mongo

app = Flask(__name__)

@app.get('/')
def index():
    return send_file(ROOT/'app'/'dashboard.html')

@app.get('/api/health')
def health():
    try:
        mongo().command('ping')
        with pg() as c: c.execute('SELECT 1')
        return jsonify(status='ok',mongo='connected',postgres='connected')
    except Exception:
        return jsonify(error='Database connection unavailable'),503

@app.get('/api/report')
def report():
    with pg() as c:
        row=c.execute('SELECT report FROM pipeline_runs ORDER BY completed_at DESC LIMIT 1').fetchone()
    return jsonify(row[0]) if row else (jsonify(error='Run the pipeline first'),404)

@app.get('/download/<name>')
def download(name):
    if name not in ['latest.json','daily_metrics.csv','executive_summary.md']:
        return jsonify(error='Not found'),404
    path=ROOT/'reports'/name
    if not path.exists(): return jsonify(error='Run the pipeline first'),404
    return send_file(path,as_attachment=True)

if __name__=='__main__':
    app.run(host='127.0.0.1',port=8090,debug=False)
