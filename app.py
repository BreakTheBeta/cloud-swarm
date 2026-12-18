import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from swarm import Run

def allowed_origins(extra):
    origins = {host: 'http://' + host for host in ('localhost:8791', '127.0.0.1:8791')}
    if extra:
        url = urlsplit(extra)
        if (url.scheme != 'https' or not url.hostname or url.username is not None
                or url.path not in ('', '/') or url.query or url.fragment):
            raise ValueError('CLOUD_SWARM_ORIGIN must be an HTTPS origin without a path')
        origins[url.netloc] = 'https://' + url.netloc
    return origins


ORIGINS = allowed_origins(os.getenv('CLOUD_SWARM_ORIGIN'))
current = job = None


@asynccontextmanager
async def lifespan(app):
    yield
    if job and not job.done():
        current.stop.set()
        await job


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware('http')
async def guard(request, call_next):
    origin = ORIGINS.get(request.headers.get('host'))
    if not origin or request.headers.get('origin', origin) != origin:
        return Response(status_code=403)
    if request.method == 'POST' and request.headers.get('content-type') != 'application/json':
        return Response(status_code=415)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    return response


@app.get('/')
async def index():
    return HTMLResponse(Path('index.html').read_text().replace('__SLOT_K__', os.environ['SLOT_K']))


@app.get('/swarm-mark.png')
async def mark():
    return Response(Path('swarm-mark.png').read_bytes(), media_type='image/png')


@app.get('/memory.html')
async def memory():
    return HTMLResponse(Path('memory.html').read_text())


@app.post('/runs')
async def create(request: Request):
    global current, job
    if job and not job.done():
        raise HTTPException(409, 'The swarm is busy. Try again after the current run.')
    task = await message_text(request)
    if job and not job.done():
        raise HTTPException(409)
    current = Run(task)
    job = asyncio.create_task(current.run())
    return {'id': current.id}


async def message_text(request):
    length = request.headers.get('content-length', '')
    if not length.isdecimal() or not 0 < int(length) <= 32000:
        raise HTTPException(413)
    try:
        task = (await request.json())['task'].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400)
    if not 0 < len(task) <= 4000:
        raise HTTPException(400)
    return task


@app.post('/runs/{run_id}/messages')
async def message(run_id: str, request: Request):
    global current, job
    text = await message_text(request)
    run = lookup(run_id)
    if run.phase == 'Cleaning up' or run.stop.is_set():
        await asyncio.shield(job)
        run = lookup(run_id)
    if job.done():
        current = run.followup(text)
        job = asyncio.create_task(current.run())
    else:
        run.steer(text)
    return {'id': current.id}


def lookup(run_id):
    if not current or current.id != run_id:
        raise HTTPException(404)
    return current


@app.get('/runs/example')
async def example():
    return Response(Path('example.json').read_bytes(), media_type='application/json')


@app.get('/runs/{run_id}')
async def updates(run_id: str, after: int = 0):
    run = lookup(run_id)
    return dict(task=run.task, phase=run.phase, elapsed=time.monotonic()-run.start, events=run.events[max(0,after):])


@app.post('/runs/{run_id}/stop')
async def stop(run_id: str):
    lookup(run_id).stop.set()
    return {'ok': True}


async def stream_events(run, cursor):
    # A small batch avoids one network write per generated token. Event IDs
    # are offsets into the immutable run log, including during reconnection.
    previous = None
    sent = 0
    while True:
        now = time.monotonic()
        batch = run.events[cursor:cursor+512]
        if batch or previous != run.phase or now-sent >= 10:
            cursor += len(batch)
            payload = dict(phase=run.phase, elapsed=now-run.start, events=batch)
            if previous is None:
                payload['task'] = run.task
            previous = run.phase
            sent = now
            yield f'id: {cursor}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n'
        if cursor >= len(run.events) and run.events and run.events[-1]['kind']=='end':
            break
        await asyncio.sleep(0 if cursor < len(run.events) else .06)


@app.get('/runs/{run_id}/stream')
async def stream(run_id: str, request: Request):
    run = lookup(run_id)
    try:
        cursor = int(request.headers.get('last-event-id', request.query_params.get('after','0')))
    except ValueError:
        raise HTTPException(400)
    if not 0 <= cursor <= len(run.events):
        raise HTTPException(400)
    return StreamingResponse(stream_events(run, cursor), media_type='text/event-stream',
                             headers={'X-Accel-Buffering': 'no'})
