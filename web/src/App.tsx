import {
  type KeyboardEvent as ReactKeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ask, health } from "./api";
import type {
  AnswerFormula,
  AnswerImage,
  AnswerTable,
  AnswerUnit,
  AskResponse,
  ChatMessage,
  Health,
} from "./types";

const STORAGE_KEY = "grounded-wiki-chat-v1";
const MAX_STORED_MESSAGES = 24;

const EXAMPLES = [
  "What dose of aspirin is taken during a heart attack?",
  "What are the side effects of ibuprofen?",
  "What causes high blood pressure?",
  "How is type 2 diabetes treated?",
];

function newId(): string {
  return crypto.randomUUID();
}

function loadMessages(): ChatMessage[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as ChatMessage[];
    return Array.isArray(parsed) ? parsed.slice(-MAX_STORED_MESSAGES) : [];
  } catch {
    return [];
  }
}

function sourceLabel(unit: AnswerUnit): string {
  return unit.citation.section && unit.citation.section !== unit.citation.article
    ? `${unit.citation.article} › ${unit.citation.section}`
    : unit.citation.article;
}

function prettyReason(reason: string | null): string {
  switch (reason) {
    case "empty_query":
      return "That question has no searchable content words.";
    case "no_results":
      return "The archive has no article matching those words.";
    case "off_topic":
      return "The closest articles are not about this question, so I won't quote them.";
    case "low_coverage":
      return "No single passage covers enough of the question to quote it safely.";
    case "low_score":
      return "The best passage is too weak to support an answer.";
    case "no_matching_units":
      return "No citable passage in the matching articles answers this.";
    default:
      return "I couldn't find a passage I can quote without guessing.";
  }
}

function safeMathml(mathml: string): string | null {
  if (!mathml) return null;
  if (/<script|javascript:|on[a-z]+\s*=/i.test(mathml)) return null;
  return mathml;
}

function MathBlock({ formula }: { formula: AnswerFormula }) {
  const mathml = safeMathml(formula.mathml);
  if (formula.media) {
    return (
      <img
        src={formula.media.url}
        alt={formula.media.alt || formula.alt || "formula"}
        className="my-2 max-h-24"
        loading="lazy"
      />
    );
  }
  if (mathml) {
    return (
      <div
        className="mathml my-2 overflow-x-auto"
        dangerouslySetInnerHTML={{ __html: mathml }}
      />
    );
  }
  return (
    <pre className="my-2 overflow-x-auto rounded bg-slate-100 px-3 py-2 text-xs text-slate-700">
      {formula.tex || formula.alt}
    </pre>
  );
}

function Figure({ image }: { image: AnswerImage }) {
  return (
    <figure className="mt-3 overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
      <a
        href={image.url}
        target="_blank"
        rel="noreferrer"
        className="flex h-64 items-center justify-center overflow-hidden bg-slate-100"
      >
        <img
          src={image.url}
          alt={image.alt || image.caption}
          className="max-h-full max-w-full object-contain"
          loading="lazy"
        />
      </a>
      <figcaption className="space-y-1 border-t border-slate-200 px-3 py-2 text-xs text-slate-600">
        {image.caption ? <p className="text-slate-700">{image.caption}</p> : null}
        <p>
          {image.alt && image.alt !== image.caption ? (
            <span className="text-slate-500">Alt: {image.alt} · </span>
          ) : null}
          <span>License: {image.license || "unknown"}</span>
          {image.attribution ? <span> · {image.attribution}</span> : null}
        </p>
      </figcaption>
    </figure>
  );
}

function TableBlock({ table }: { table: AnswerTable }) {
  return (
    <div className="my-3 overflow-x-auto rounded-lg border border-slate-200">
      <table className="min-w-full border-collapse text-left text-sm">
        {table.caption ? (
          <caption className="border-b border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs font-medium text-slate-600">
            {table.caption}
          </caption>
        ) : null}
        {table.headers.length > 0 ? (
          <thead className="bg-slate-50">
            {table.headers.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {row.map((cell, cellIndex) => (
                  <th
                    key={cellIndex}
                    scope="col"
                    className="whitespace-nowrap border-b border-slate-200 px-3 py-2 font-semibold text-slate-700"
                  >
                    {cell}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
        ) : null}
        <tbody>
          <tr>
            {table.cells.map((cell, index) => (
              <td key={index} className="border-t border-slate-100 px-3 py-2 text-slate-700">
                {cell}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function UnitBlock({ unit, index }: { unit: AnswerUnit; index: number }) {
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <a
          href={unit.citation.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-800 ring-1 ring-emerald-200 hover:bg-emerald-100"
        >
          <span className="tabular-nums">[{index + 1}]</span>
          <span>{sourceLabel(unit)}</span>
        </a>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-500">
          {unit.unit_type.replaceAll("_", " ")}
        </span>
        <a
          href={unit.citation.source_url}
          target="_blank"
          rel="noreferrer"
          className="ml-auto text-slate-400 underline decoration-dotted hover:text-slate-600"
          title="Open the same section on Wikipedia"
        >
          Wikipedia ↗
        </a>
      </div>
      <blockquote className="border-l-4 border-emerald-300 pl-3 text-[0.98rem] leading-relaxed text-slate-800">
        {unit.text}
      </blockquote>
      {unit.table ? <TableBlock table={unit.table} /> : null}
      {unit.formulas.map((formula, formulaIndex) => (
        <MathBlock key={formulaIndex} formula={formula} />
      ))}
      {unit.images.map((image) => (
        <Figure key={image.path} image={image} />
      ))}
    </article>
  );
}

function AnswerCard({ answer }: { answer: AskResponse }) {
  if (answer.refused) {
    return (
      <div className="space-y-3">
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-950">
          <p className="font-medium">I couldn't find a passage I can quote.</p>
          <p className="mt-1 text-sm text-amber-800">{prettyReason(answer.reason)}</p>
          <p className="mt-2 text-xs text-amber-700">
            No text is generated here: an answer is only shown when it is verbatim from a cited
            article.
          </p>
        </div>
        {answer.nearby.length > 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Nearby articles
            </p>
            <ul className="mt-2 divide-y divide-slate-100">
              {answer.nearby.map((item) => (
                <li key={item.path}>
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="block py-2 text-sm text-emerald-800 hover:underline"
                  >
                    {item.title}
                  </a>
                  {item.snippet ? (
                    <p className="pb-2 text-xs text-slate-500">{item.snippet}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2 text-xs">
        {answer.units.map((unit, index) => (
          <a
            key={`${unit.citation.path}-${unit.citation.anchor}-${index}`}
            href={unit.citation.url}
            target="_blank"
            rel="noreferrer"
            className="rounded-full bg-emerald-50 px-2.5 py-1 font-medium text-emerald-800 ring-1 ring-emerald-200 hover:bg-emerald-100"
          >
            [{index + 1}] {sourceLabel(unit)}
          </a>
        ))}
      </div>
      {answer.units.map((unit, index) => (
        <UnitBlock
          key={`${unit.citation.path}-${unit.citation.anchor}-${unit.text.slice(0, 24)}-${index}`}
          unit={unit}
          index={index}
        />
      ))}
      <p className="text-xs text-slate-400">
        Quoted verbatim from the archive snapshot {answer.snapshot.date}. No model wrote these
        words.
      </p>
      <p className="mt-1 text-[11px] text-slate-400">
        Note: citations point to a relevant article/section; the exact subsection may not be the
        one you expected.
      </p>
    </div>
  );
}

function AssistantMessage({ message }: { message: ChatMessage }) {
  if (message.error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
        <p className="font-medium">Request failed</p>
        <p className="mt-1">{message.error}</p>
      </div>
    );
  }
  return message.answer ? <AnswerCard answer={message.answer} /> : null;
}

export default function App() {
  const [messages, setMessages] = useState<ChatMessage[]>(loadMessages);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [info, setInfo] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    health()
      .then(setInfo)
      .catch((error: unknown) => {
        setHealthError(error instanceof Error ? error.message : String(error));
      });
  }, []);

  useEffect(() => {
    const stored = messages.slice(-MAX_STORED_MESSAGES);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
    } catch {
      // Storage may be full or disabled; the chat still works for this session.
    }
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const snapshot = useMemo(() => {
    const last = [...messages].reverse().find((message) => message.answer)?.answer;
    return last?.snapshot ?? null;
  }, [messages]);

  const submit = useCallback(
    async (question: string) => {
      const query = question.trim();
      if (!query || pending) return;
      const userMessage: ChatMessage = { id: newId(), role: "user", text: query };
      setMessages((current) => [...current, userMessage]);
      setDraft("");
      setPending(true);
      try {
        const answer = await ask(query, 3);
        setMessages((current) => [
          ...current,
          { id: newId(), role: "assistant", text: "", answer },
        ]);
      } catch (error: unknown) {
        setMessages((current) => [
          ...current,
          {
            id: newId(),
            role: "assistant",
            text: "",
            error: error instanceof Error ? error.message : String(error),
          },
        ]);
      } finally {
        setPending(false);
        inputRef.current?.focus();
      }
    },
    [pending],
  );

  const clear = useCallback(() => {
    setMessages([]);
    localStorage.removeItem(STORAGE_KEY);
    inputRef.current?.focus();
  }, []);

  const onKeyDown = (event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit(draft);
    }
  };

  return (
    <div className="flex min-h-dvh flex-col bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex w-full max-w-4xl flex-wrap items-center gap-3 px-4 py-3">
          <div className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="grid h-9 w-9 place-items-center rounded-xl bg-emerald-600 text-lg font-bold text-white shadow-sm"
            >
              G
            </span>
            <div>
              <h1 className="text-base font-semibold leading-tight">Grounded Wiki</h1>
              <p className="text-xs text-slate-500">Verbatim answers with citations · by Bogdan Merza</p>
            </div>
          </div>
          <div className="ml-auto flex items-center gap-2 text-xs">
            {info ? (
              <span
                className="hidden rounded-full bg-slate-100 px-2.5 py-1 text-slate-600 sm:inline"
                title={`${info.archive.flavour} · ${info.archive.uuid}`}
              >
                {info.archive.title} · {info.archive.snapshot_date} ·{" "}
                {info.archive.language === "eng" ? "English" : info.archive.language} ·{" "}
                {info.archive.article_count.toLocaleString()} articles
              </span>
            ) : snapshot ? (
              <span className="hidden rounded-full bg-slate-100 px-2.5 py-1 text-slate-600 sm:inline">
                {snapshot.title} · {snapshot.date}
              </span>
            ) : null}
            <button
              type="button"
              onClick={clear}
              className="rounded-lg border border-slate-200 px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-500"
            >
              Clear
            </button>
          </div>
        </div>
      </header>

      {healthError ? (
        <div className="border-b border-rose-200 bg-rose-50 px-4 py-2 text-center text-xs text-rose-800">
          Archive health check failed: {healthError}
        </div>
      ) : null}

      <main className="mx-auto w-full max-w-4xl flex-1 px-4 pb-40 pt-6">
        <div aria-live="polite" className="space-y-6">
          {messages.length === 0 ? (
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
              <h2 className="text-xl font-semibold">Ask the archive, not a model</h2>
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
                Every answer is a verbatim passage from an offline Wikipedia snapshot, linked to
                its article and section. If no passage covers the question, the app refuses and
                suggests nearby articles instead of guessing.
              </p>
              <div className="mt-5 grid gap-2 sm:grid-cols-2">
                {EXAMPLES.map((example) => (
                  <button
                    key={example}
                    type="button"
                    onClick={() => void submit(example)}
                    className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm text-slate-700 transition hover:border-emerald-300 hover:bg-emerald-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-500"
                  >
                    {example}
                  </button>
                ))}
              </div>
              <p className="mt-4 text-xs text-slate-400">
                Press <kbd className="rounded border border-slate-300 px-1">Enter</kbd> to send,{" "}
                <kbd className="rounded border border-slate-300 px-1">Shift</kbd>+
                <kbd className="rounded border border-slate-300 px-1">Enter</kbd> for a new line.
              </p>
            </section>
          ) : null}

          {messages.map((message) =>
            message.role === "user" ? (
              <div key={message.id} className="flex justify-end">
                <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-emerald-700 px-4 py-2.5 text-sm text-white shadow-sm">
                  {message.text}
                </p>
              </div>
            ) : (
              <div key={message.id} className="space-y-1">
                <p className="text-xs font-medium uppercase tracking-wide text-slate-400">
                  Grounded answer
                </p>
                <AssistantMessage message={message} />
              </div>
            ),
          )}

          {pending ? (
            <div className="space-y-2" aria-label="Searching the archive">
              <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200" />
              <div className="h-24 animate-pulse rounded-xl bg-slate-200/70" />
              <p className="text-xs text-slate-400">Reading articles and verifying quotes…</p>
            </div>
          ) : null}
          <div ref={bottomRef} />
        </div>
      </main>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          void submit(draft);
        }}
        className="fixed inset-x-0 bottom-0 border-t border-slate-200 bg-white/95 px-4 py-3 backdrop-blur"
      >
        <div className="mx-auto flex w-full max-w-4xl items-end gap-2">
          <label htmlFor="question" className="sr-only">
            Ask a question
          </label>
          <textarea
            id="question"
            ref={inputRef}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            rows={2}
            maxLength={500}
            placeholder="Ask a medical question… (Ctrl/Cmd+K to focus)"
            className="max-h-40 min-h-[3rem] flex-1 resize-y rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-200"
          />
          <button
            type="submit"
            disabled={pending || draft.trim().length === 0}
            className="h-11 rounded-xl bg-emerald-700 px-4 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-800 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {pending ? "Searching…" : "Ask"}
          </button>
        </div>
        <p className="mx-auto mt-1 w-full max-w-4xl text-[11px] text-slate-400">
          Answers quote the archive verbatim. Text, images, tables, and formulas stay inside their
          cited source.
        </p>
      </form>
    </div>
  );
}
