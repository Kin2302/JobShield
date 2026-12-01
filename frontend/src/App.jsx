import React, { useLayoutEffect, useRef, useState } from 'react';
import HomePage from './HomePage.jsx';
import DetectiveLoading from './DetectiveLoading.jsx';
import ResultTree from './ResultTree.jsx';

const MAX_TEXT_LENGTH = 10_000;

const feedbackForm = {
  formUrl: import.meta.env.VITE_FEEDBACK_FORM_URL,
  labelEntry: import.meta.env.VITE_FEEDBACK_LABEL_ENTRY,
  codesEntry: import.meta.env.VITE_FEEDBACK_CODES_ENTRY,
};

function parseGoogleFormUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !URL.canParse(rawUrl)) return null;
  const url = new URL(rawUrl);
  if (url.origin !== 'https://docs.google.com' ||
      url.username || url.password ||
      !/^\/forms\/d\/e\/[\w-]+\/viewform$/.test(url.pathname)) return null;
  return url;
}

function feedbackUrl(label, findings, { formUrl, labelEntry, codesEntry }) {
  if (!['suspicious', 'not_detected'].includes(label)) return null;
  if (!/^entry\.\d+$/.test(labelEntry) ||
      !/^entry\.\d+$/.test(codesEntry) ||
      labelEntry === codesEntry) return null;

  const url = parseGoogleFormUrl(formUrl);
  if (!url) return null;

  const codes = ['G01', 'G02', 'G03', 'G04', 'G05', 'G06', 'G07', 'G08'].filter(code =>
    findings.some(finding => finding.code === code)
  );

  url.search = new URLSearchParams({
    [labelEntry]: label === 'suspicious' ? 'Đáng ngờ' : 'Chưa phát hiện',
    [codesEntry]: codes.join(', ') || 'Không có mã dấu hiệu',
  }).toString();
  url.hash = '';
  return url.href;
}

function contributeUrl(rawUrl) {
  const url = parseGoogleFormUrl(rawUrl);
  if (!url) return null;
  url.search = '';
  url.hash = '';
  return url.href;
}

async function errorMessageForResponse(response) {
  if (response.status === 429) {
    return 'Bạn đã gửi quá nhiều yêu cầu trong thời gian ngắn (tối đa 20 lượt/phút). Vui lòng chờ một lát rồi thử lại.';
  }
  if (response.status === 413) {
    return 'Nội dung gửi lên vượt quá dung lượng tối đa (32 KB). Vui lòng rút gọn và thử lại.';
  }
  if (response.status === 400) {
    try {
      const problem = await response.json();
      if (typeof problem?.title === 'string' && problem.title.trim()) return problem.title.trim();
    } catch {
      // Ignore malformed error body and fall back to default 400 message.
    }
    return 'Nội dung không hợp lệ hoặc vượt quá giới hạn 10.000 ký tự. Vui lòng kiểm tra lại.';
  }
  if ([502, 503, 504].includes(response.status)) {
    return 'Dịch vụ phân tích đang bận hoặc tạm gián đoạn. Bạn có thể thử lại sau vài giây.';
  }
  return 'Chưa thể phân tích nội dung. Bạn có thể thử lại.';
}

function validAnalysis(result, text) {
  if (!['suspicious', 'not_detected'].includes(result?.label) ||
      !Array.isArray(result.sentences) || !Array.isArray(result.findings) ||
      (result.label === 'suspicious') !== (result.findings.length > 0)) return false;

  const ids = new Set();
  let previousEnd = 0;
  for (const sentence of result.sentences) {
    if (!sentence || typeof sentence.id !== 'string' || !sentence.id || ids.has(sentence.id) ||
        !Number.isInteger(sentence.start) || !Number.isInteger(sentence.end) ||
        sentence.start < previousEnd || sentence.end <= sentence.start || sentence.end > text.length ||
        text.slice(sentence.start, sentence.end) !== sentence.text) return false;
    ids.add(sentence.id);
    previousEnd = sentence.end;
  }
  return ids.size > 0 && result.findings.every(finding =>
    typeof finding?.code === 'string' && Array.isArray(finding.evidenceSentenceIds) &&
    finding.evidenceSentenceIds.length > 0 && finding.evidenceSentenceIds.every(id => ids.has(id)));
}

export default function App() {
  const [screen, setScreen] = useState('home');
  const [text, setText] = useState('');
  const [caseTitle, setCaseTitle] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const main = useRef(null);
  const previousScreen = useRef(screen);
  const pending = useRef(false);

  useLayoutEffect(() => {
    if (screen === previousScreen.current) return;
    previousScreen.current = screen;
    main.current.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [screen]);

  function openInput(sample = '', title = '') {
    setCaseTitle(title);
    setText(sample);
    setError('');
    setResult(null);
    setScreen('input');
  }

  async function analyze(event) {
    event.preventDefault();
    if (!text.trim() || pending.current) return;
    if (text.length > MAX_TEXT_LENGTH) {
      setError('Nội dung vượt quá giới hạn 10.000 ký tự. Vui lòng rút gọn trước khi kiểm tra.');
      return;
    }
    pending.current = true;
    setError('');
    setScreen('loading');
    try {
      const response = await fetch('/api/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
        signal: AbortSignal.timeout(150000),
      });
      if (!response.ok) throw new Error(await errorMessageForResponse(response));
      const analysis = await response.json();
      if (!validAnalysis(analysis, text)) throw new Error('Dịch vụ trả về kết quả không hợp lệ.');
      setResult(analysis);
      setScreen('result');
    } catch (cause) {
      const message = cause.name === 'TimeoutError' ? 'Dịch vụ phản hồi quá lâu. Bạn có thể thử lại.'
        : cause instanceof TypeError || cause instanceof SyntaxError ? 'Chưa nhận được kết quả từ dịch vụ. Bạn có thể thử lại.'
        : cause.message;
      setError(message);
      setScreen('input');
    } finally {
      pending.current = false;
    }
  }

  const overLimit = text.length > MAX_TEXT_LENGTH;
  const feedbackHref = result && feedbackUrl(result.label, result.findings, feedbackForm);
  const contributeHref = contributeUrl(import.meta.env.VITE_CONTRIBUTE_CASE_FORM_URL);
  return (
    <>
      <a href="#content" className="skip-link">Đến nội dung chính</a>
      <header className={screen === 'home' ? 'site-header' : 'site-header story-header'}>
        <div className="header-inner">
          <button className="brand" type="button" disabled={screen === 'loading'}
            onClick={() => setScreen('home')} aria-label="JobShield — Trang chủ">
            <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M8 3H4v4m12-4h4v4M4 17v4h4m8 0h4v-4"/><circle cx="11" cy="11" r="4"/><path d="m14 14 4 4"/></svg> JobShield
          </button>
          {screen === 'home' ? (
            <button className="header-action" type="button" onClick={() => openInput()}>Vào công cụ <span aria-hidden="true">↗</span></button>
          ) : (
            <div className="story-progress" aria-label="Tiến trình kiểm tra"><div aria-hidden="true">{['input', 'loading', 'result'].map((s, i, all) => <i key={s} data-lit={i <= all.indexOf(screen)} />)}</div>{({input: 'Hồ sơ đến tay', loading: 'Đang điều tra', result: 'Bảng manh mối'})[screen]}</div>
          )}
        </div>
      </header>
      <main id="content" tabIndex={-1} ref={main}>
        {screen === 'home' && <HomePage onStart={openInput} contributeHref={contributeHref} />}
        {screen === 'input' && (
          <section className="entry page-shell">
            <h1>Hồ sơ đến tay</h1><div className="case-desk"><aside className="desk-note">Ghi chú của Soi<strong>{caseTitle ? 'Hồ sơ đã đến. Bạn kiểm tra lại nội dung nhé.' : 'Dán hồ sơ lên tờ giấy này để tôi xem nhé.'}</strong></aside>
            <form onSubmit={analyze}>
              <label htmlFor="input">{caseTitle || 'Tin tuyển dụng hoặc đoạn hội thoại'}</label>
              <p id="input-hint">Nội dung được tách câu và phân tích cục bộ, không gửi sang dịch vụ bên thứ ba.</p>
              <textarea id="input" value={text} aria-describedby="input-hint" autoComplete="off"
                placeholder="Dán nội dung vào đây…" onChange={event => { setText(event.target.value); setError(''); }} />
              <p className="char-counter" data-over={overLimit}>
                {text.length.toLocaleString('vi-VN')} / 10.000 ký tự{overLimit ? ' — Vượt giới hạn cho phép' : ''}
              </p>
              {error && <p className="input-error" role="alert">{error}</p>}
              <div className="entry-actions">
                <button className="secondary" type="button" onClick={() => setScreen('home')}>Về trang chủ</button>
                <button className="primary" disabled={!text.trim() || overLimit}>{error ? 'Thử lại' : 'Kiểm tra'} <span aria-hidden="true">→</span></button>
              </div>
            </form></div>
          </section>
        )}
        {screen === 'loading' && <DetectiveLoading text={text} />}
        {screen === 'result' && (
          <div className="page-shell result-page">
            <ResultTree caseTitle={caseTitle} text={text} label={result.label}
              findings={result.findings} sentences={result.sentences}
              explanations={result.explanations} cases={result.cases} possibleNextSteps={result.possibleNextSteps} />
            <div className="result-actions">
              <button type="button" className="primary" onClick={() => openInput()}>Kiểm tra nội dung khác</button>
              {feedbackHref && <a href={feedbackHref} target="_blank" rel="noopener noreferrer">Góp ý kết quả ↗</a>}
              {contributeHref && <a href={contributeHref} target="_blank" rel="noopener noreferrer">Đóng góp tình huống thực tế ↗</a>}
            </div>
          </div>
        )}
      </main>
    </>
  );
}
