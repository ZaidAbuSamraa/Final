"use client";

import { words } from "@/lib/format";
import type { Body, Json } from "@/lib/types";

const FIXED = new Set(["day", "platform"]); // the plan's structure; the API refuses changes too
const LISTS = new Set(["hashtags", "fact_ids"]);

/** Editable form for the structured JSON of any content item. */
export function BodyEditor({ body, language, formats, onChange }: { body: Body; language: string; formats: string[]; onChange: (b: Body) => void }) {
  const set = (key: string, value: Json) => onChange({ ...body, [key]: value });
  const textDir = language === "ar" ? "rtl" : "ltr";
  return (
    <div className="stack-sm">
      {Object.entries(body).map(([key, value]) => {
        if (value === null || FIXED.has(key)) return null;
        if (key === "format" || key === "slot") {
          const options = key === "slot" ? ["morning", "midday", "evening"] : formats;
          return (
            <label key={key} className="field"><span>{key}</span>
              <select value={String(value)} onChange={(e) => set(key, e.target.value)}>{options.map((o) => <option key={o}>{o}</option>)}</select>
            </label>
          );
        }
        if (Array.isArray(value)) {
          if (LISTS.has(key)) {
            return (
              <label key={key} className="field"><span>{words(key)} (separate with spaces)</span>
                <input dir="auto" defaultValue={value.join(" ")} onChange={(e) => set(key, e.target.value.split(/[\s,]+/).filter(Boolean))} />
              </label>
            );
          }
          return (
            <fieldset key={key}><legend>{words(key)}</legend>
              <div className="stack-sm">
                {value.map((v, i) => (
                  <input key={i} dir={textDir} aria-label={`${key} ${i + 1}`} value={String(v)} onChange={(e) => set(key, value.map((x, n) => (n === i ? e.target.value : x)))} />
                ))}
              </div>
            </fieldset>
          );
        }
        if (typeof value === "object") {
          return (
            <fieldset key={key}><legend>{key === "ar" ? "Arabic" : "English"}</legend>
              <BodyEditor body={value} language={key} formats={formats} onChange={(b) => set(key, b)} />
            </fieldset>
          );
        }
        const long = String(value).length > 70 || ["body", "long", "caption", "short"].includes(key);
        const planning = key === "goal" || key === "visual_idea";
        const props = { dir: planning ? ("ltr" as const) : (textDir as "rtl" | "ltr"), value: String(value), onChange: (e: { target: { value: string } }) => set(key, e.target.value) };
        return (
          <label key={key} className="field"><span>{words(key)}</span>
            {long ? <textarea rows={key === "long" || key === "body" ? 7 : 3} {...props} /> : <input {...props} />}
          </label>
        );
      })}
    </div>
  );
}
