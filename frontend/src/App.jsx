import { useEffect, useMemo, useRef, useState } from 'react';
import axios from 'axios';
import {
  AlignLeft, ArrowDownToLine, ArrowRight, AudioLines, BookOpen, Check,
  CheckCheck, CircleHelp, Clapperboard, FileAudio, FolderOpen,
  Link2, List, LoaderCircle, MessageCircle, Plus, Send, Sparkles, Upload, X,
} from 'lucide-react';
import './App.css';

const defaultApi = window.location.hostname.endsWith('.onrender.com')
  ? 'https://video-summarizer-with-rag-backend1.onrender.com' : '/api';
const API = (import.meta.env.VITE_API_URL?.trim() || defaultApi).replace(/\/+$/, '');
const AUDIO = ['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg'];
const VIDEO = ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v'];
const FORMATS = [...VIDEO, ...AUDIO];
const insights = [
  { key: 'summary', title: 'Summary', icon: AlignLeft, detail: 'A concise overview of the recording.' },
  { key: 'key_points', title: 'Key points', icon: List, detail: 'The ideas worth remembering.' },
  { key: 'key_moments', title: 'Key moments', icon: Clapperboard, detail: 'Highlights from the conversation.' },
  { key: 'action_items', title: 'Action items', icon: CheckCheck, detail: 'Decisions and next steps.' },
];
const extension = (name) => name.toLowerCase().split('.').pop();

function errorText(err) {
  const detail = err.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join(' ');
  if (!axios.isAxiosError(err)) return err.message || 'The request failed. Please try again.';
  return err.response ? 'The request failed. Please try again.' : 'Could not reach the analysis server. Check your connection and try again.';
}

function Cassette() {
  return <div className="art" aria-hidden="true">
    <div className="tape">
      <i className="screw tl" /><i className="screw tr" /><i className="screw bl" /><i className="screw br" />
      <div className="tape-label">
        <div className="tape-type"><b>A</b><span>STUDIO MASTER</span><strong>C–60</strong></div>
        <div className="tape-stripes" />
        <div className="window"><i className="reel" /><i className="spool" /><i className="reel" /></div>
        <div className="tape-caption">NORMAL BIAS <span>STEREO</span></div>
      </div>
      <div className="tape-base"><i /><i /></div>
    </div>
  </div>;
}

function Guide({ dialog }) {
  return <dialog ref={dialog} aria-labelledby="guide-title">
    <div className="section-head"><h2 id="guide-title">Studio guide</h2><button className="icon-btn" aria-label="Close guide" onClick={() => dialog.current.close()}><X /></button></div>
    <h3>Choose a source</h3><p>Upload a recording with speech or paste a public video link. If the host blocks the link, upload the file directly.</p>
    <h3>Supported file formats</h3><p>Video · {VIDEO.join(', ').toUpperCase()}<br />Audio · {AUDIO.join(', ').toUpperCase()}</p>
    <h3>Review your analysis</h3><p>Read the notes and transcript, ask follow-up questions, or download the report as a PDF. Starting a new session clears the current recording.</p>
  </dialog>;
}

function SourceForm({ onComplete }) {
  const [mode, setMode] = useState('upload');
  const [file, setFile] = useState(null);
  const [url, setUrl] = useState('');
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  const fileInput = useRef(null);

  function selectFile(selected) {
    if (!selected || busy) return;
    const valid = selected.name.includes('.') && FORMATS.includes(extension(selected.name));
    setError(!valid ? 'Choose a supported video or audio format. See the studio guide for the full list.' : !selected.size ? 'This file is empty. Choose a recording with audio.' : '');
    setFile(valid && selected.size ? selected : null);
  }

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    if (mode === 'upload' && !file) {
      setError('Choose a video or audio file to analyze.');
      fileInput.current?.focus();
      return;
    }
    if (mode === 'url') {
      try {
        if (!['http:', 'https:'].includes(new URL(url.trim()).protocol)) throw new Error();
      } catch {
        setError('Enter a full video URL beginning with https:// or http://.');
        return;
      }
    }
    setBusy(true);
    setProgress(0);
    setError('');
    try {
      let response;
      if (mode === 'upload') {
        const body = new FormData();
        body.append('file', file);
        response = await axios.post(API + '/upload', body, {
          onUploadProgress: ({ loaded, total }) => { if (total) setProgress(Math.round(loaded * 100 / total)); },
        });
      } else {
        response = await axios.post(API + '/process', { url: url.trim() });
      }
      if (typeof response.data?.transcript !== 'string' || !response.data.transcript.trim()) {
        throw new Error('The server did not return a transcript. Check the API address and try again.');
      }
      onComplete({ ...response.data, file: mode === 'upload' ? file : null });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return <div className="workspace">
    <section className="panel source-panel">
      <div className="section-head"><h2>Add a source</h2><span className="head-icon"><FolderOpen size={20} /></span></div>
      <form onSubmit={submit} noValidate>
        <fieldset disabled={busy}>
          <div className="modes" role="group" aria-label="Source type">
            {[['upload', Upload, 'Upload file'], ['url', Link2, 'Video URL']].map(([value, Icon, label]) =>
              <button key={value} type="button" aria-pressed={mode === value} onClick={() => { setMode(value); setError(''); }}><Icon size={16} />{label}</button>)}
          </div>
          {mode === 'upload' ? <div className={'drop-area' + (dragging ? ' dragging' : '')}
            onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => { event.preventDefault(); setDragging(false); selectFile(event.dataTransfer.files[0]); }}>
            <label className="file-picker">
              <input ref={fileInput} type="file" aria-label="Choose video or audio file" accept={FORMATS.map((ext) => '.' + ext).join(',')}
                onChange={(event) => { selectFile(event.target.files[0]); event.target.value = ''; }} />
              <span className="picker-icon">{file ? <FileAudio /> : <Upload />}</span>
              <strong>{file ? file.name : 'Drop your recording here'}</strong>
              <span>{file ? (file.size / 1048576).toFixed(2) + ' MB' : <>or <u>browse files</u></>}</span>
              {!file && <small>MP4, MOV, MP3, WAV and more</small>}
            </label>
            {file && <button type="button" className="remove" aria-label="Remove selected file" onClick={() => { setFile(null); setError(''); }}><X size={16} /></button>}
          </div> : <div className="link-entry">
            <label htmlFor="source-url">Public video URL</label>
            <div className="input-wrap"><Link2 size={18} /><input id="source-url" type="url" placeholder="https://…" value={url} onChange={(e) => { setUrl(e.target.value); setError(''); }} /></div>
            <p>Paste a link to a public video with captions or an audio track.</p>
          </div>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className="primary" type="submit">{busy ? <LoaderCircle className="spin" size={18} /> : <Sparkles size={17} />}{busy ? 'Analyzing recording…' : 'Analyze recording'}<ArrowRight size={18} className="trailing" /></button>
        </fieldset>
        {busy && <div role="status" className="progress">{mode === 'upload' && progress < 100 ? `Uploading recording · ${progress}%` : 'Preparing your transcript and analysis…'}
          {mode === 'upload' && progress < 100 && <progress value={progress} max="100" />}</div>}
      </form>
    </section>
    <aside className="panel output-panel">
      <div className="section-head"><h2>Inside your analysis</h2><BookOpen size={19} /></div>
      <div className="output-list">{insights.map(({ key, title, icon: Icon, detail }) => <div key={key} className="output-row"><span className={'feature-icon ' + key}><Icon size={19} /></span><div><h3>{title}</h3><p>{detail}</p></div></div>)}</div>
      <div className="output-foot"><MessageCircle size={15} /> Includes transcript Q&amp;A and PDF export</div>
    </aside>
  </div>;
}

function Notes({ content }) {
  return <div className="notes">{(content || 'No details were returned.').split('\n').filter((s) => s.trim()).map((line, i) => {
    const bullet = /^\s*[-*•]\s+/.test(line);
    return <p key={i} className={bullet ? 'bullet' : undefined}>{line.replace(/^\s*[-*•]\s+/, '').split(/\*\*(.+?)\*\*/g).map((part, j) => j % 2 ? <strong key={j}>{part}</strong> : part)}</p>;
  })}</div>;
}

function Transcript({ text, source }) {
  const highlight = useRef(null);
  const start = useMemo(() => {
    if (!source) return -1;
    // Python counts Unicode code points. JavaScript string offsets count UTF-16 units.
    if (Number.isInteger(source.start)) {
      const offset = Array.from(text).slice(0, source.start).join('').length;
      if (text.startsWith(source.quote, offset)) return offset;
    }
    return text.indexOf(source.quote);
  }, [text, source]);
  useEffect(() => {
    if (highlight.current) {
      highlight.current.focus({ preventScroll: true });
      highlight.current.scrollIntoView({ block: 'center' });
    }
  }, [source]);
  return <div className="notes transcript">{start < 0 ? text : <>
    {text.slice(0, start)}<mark ref={highlight} tabIndex={-1}>{source.quote}</mark>{text.slice(start + source.quote.length)}
  </>}</div>;
}

function Results({ data, onReset }) {
  const [active, setActive] = useState('summary');
  const [source, setSource] = useState(null);
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState([]);
  const [asking, setAsking] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState('');
  const log = useRef(null);
  const heading = useRef(null);
  const scope = data.analysis_id ? '?analysis_id=' + encodeURIComponent(data.analysis_id) : '';
  useEffect(() => {
    heading.current?.focus();
    if (!data.file) return;
    const src = URL.createObjectURL(data.file);
    setPreview(src);
    return () => URL.revokeObjectURL(src);
  }, [data.file]);
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight; }, [messages, asking]);
  async function ask(event) {
    event.preventDefault();
    const query = question.trim();
    if (!query || asking || resetting) return;
    setAsking(true);
    setQuestion('');
    setMessages((items) => [...items, { role: 'you', text: query }]);
    try {
      const previous = messages.at(-1);
      const previousTurn = previous?.grounded
        ? { question: previous.question.slice(0, 4000), answer: previous.text.slice(0, 4000) } : null;
      const response = await axios.post(API + '/chat' + scope, { query, previous_turn: previousTurn });
      if (typeof response.data?.answer !== 'string' || !response.data.answer.trim()) {
        throw new Error('The server did not return an answer. Please retry.');
      }
      setMessages((items) => [...items, {
        role: 'studio', question: query, text: response.data.answer,
        grounded: response.data.grounded, sources: response.data.sources || [],
      }]);
    } catch (err) {
      setMessages((items) => [...items, { role: 'error', text: errorText(err) }]);
      setQuestion(query);
    } finally { setAsking(false); }
  }
  async function reset() {
    setResetting(true);
    setError('');
    try {
      const response = await axios.post(API + '/reset' + scope);
      if (response.data?.status !== 'success') throw new Error('The server did not confirm the reset. Please retry.');
      onReset();
    } catch (err) {
      if (err.response?.status === 409) onReset();
      else setError(errorText(err));
    } finally { setResetting(false); }
  }
  return <>
    <section className="report-head"><span className="complete"><Check size={15} /> Analysis complete</span>
      <h1 tabIndex="-1" ref={heading}>{data.title || 'Recording analysis'}</h1>
      <div className="actions"><a href={API + '/download/transcript' + scope} className="small-btn" download><ArrowDownToLine size={16} /> Report PDF</a>
        {data.media_available && <a href={API + '/download/media' + scope} className="small-btn" download><ArrowDownToLine size={16} /> Source media</a>}
        <button className="small-btn" onClick={reset} disabled={asking || resetting}><Plus size={16} />{resetting ? 'Clearing…' : 'New session'}</button></div>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
    <div className="workspace results"><section className="panel report"><h2>Analysis notes</h2>
      {preview && (AUDIO.includes(extension(data.file.name)) ? <audio controls src={preview} /> : <video controls src={preview} />)}
      <div className="note-tabs" role="group" aria-label="Analysis sections">{[...insights, { key: 'transcript', title: 'Transcript' }].map(({ key, title }) => <button key={key} onClick={() => setActive(key)} aria-pressed={active === key}>{title}</button>)}</div>
      {active === 'transcript' ? <Transcript text={data.transcript} source={source} /> : <Notes content={data[active]} />}</section>
      <aside className="panel chat"><div className="section-head"><h2>Ask the recording</h2><MessageCircle size={19} /></div>
        <div className="chat-log" ref={log} role="log" aria-label="Conversation">
          {!messages.length && <p className="empty">Ask about a decision, an example, or a detail from the transcript.</p>}
          {messages.map((item, i) => <div key={i} className={'message ' + item.role}>
            <b>{item.role === 'you' ? 'You' : item.role === 'error' ? 'Request failed' : 'Studio'}</b>
            <Notes content={item.text} />
            {item.sources?.length > 0 && <details className="evidence">
              <summary>Transcript evidence ({item.sources.length})</summary>
              {item.sources.map((excerpt) => <blockquote key={excerpt.passage + ':' + excerpt.quote}>
                <p>{excerpt.quote}</p>
                <button type="button" onClick={() => { setSource({ ...excerpt }); setActive('transcript'); }}>
                  Show passage {excerpt.passage} in transcript <ArrowRight size={13} />
                </button>
              </blockquote>)}
            </details>}
          </div>)}
          {asking && <p className="empty">Finding an answer…</p>}
        </div>
        <form className="chat-form" onSubmit={ask}><input aria-label="Question about this recording" placeholder="Ask a question…" value={question} disabled={resetting || asking} onChange={(e) => setQuestion(e.target.value)} /><button className="send" aria-label="Send question" disabled={!question.trim() || asking || resetting}><Send size={17} /></button></form>
      </aside>
    </div>
  </>;
}

export default function App() {
  const [data, setData] = useState(null);
  const [reportId, setReportId] = useState(() => new URLSearchParams(window.location.search).get('analysis'));
  const [restoreError, setRestoreError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const guide = useRef(null);
  function showReport(report) {
    const address = new URL(window.location.href);
    if (report?.analysis_id) address.searchParams.set('analysis', report.analysis_id);
    else address.searchParams.delete('analysis');
    window.history.replaceState(null, '', address);
    setRestoreError('');
    setReportId(report?.analysis_id || null);
    setData(report);
  }
  useEffect(() => {
    if (!reportId || data?.analysis_id === reportId) return;
    const controller = new AbortController();
    axios.get(API + '/analysis', { params: { analysis_id: reportId }, signal: controller.signal })
      .then(({ data: report }) => {
        if (report.analysis_id !== reportId || typeof report.transcript !== 'string') {
          throw new Error('The server did not return the requested report.');
        }
        setData(report);
      })
      .catch((err) => { if (!controller.signal.aborted) setRestoreError(errorText(err)); });
    return () => controller.abort();
  }, [reportId, data?.analysis_id, attempt]);
  return <>
    <header className="mast"><div className="frame mast-inner"><div className="brand"><span className="brand-mark"><AudioLines size={24} strokeWidth={2.6} /></span>Video Insight <em>Studio</em></div>
      <button className="guide-btn" onClick={() => guide.current.showModal()}><CircleHelp size={16} /> Studio guide</button></div></header>
    <main className="frame">{data ? <Results data={data} onReset={() => showReport(null)} /> : reportId ?
      <section className="report-head">{restoreError ? <>
        <p className="error" role="alert">{restoreError}</p>
        <div className="actions"><button className="small-btn" onClick={() => { setRestoreError(''); setAttempt(attempt + 1); }}>Retry</button>
          <button className="small-btn" onClick={() => showReport(null)}>Add a recording</button></div>
      </> : <p role="status">Opening recording…</p>}</section> : <>
      <section className="hero"><div className="intro"><h1>Analyze a<br /><em>recording.</em></h1><p>Turn video and audio into clear notes, key moments, and a transcript you can chat with.</p></div><Cassette /></section>
      <SourceForm onComplete={showReport} /></>}</main>
    <footer className="frame footer"><AudioLines size={15} /><span>Video Insight Studio</span></footer>
    <Guide dialog={guide} />
  </>;
}
