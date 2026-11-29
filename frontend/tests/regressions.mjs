// Render the actual pages with controlled query results; no browser or extra dependencies.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { runInThisContext } from "node:vm";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import ts from "typescript";

const require = createRequire(import.meta.url);
const src = resolve(dirname(fileURLToPath(import.meta.url)), "../src");
const cache = new Map();
let query;
const mutation = { reset() {}, mutate() {}, isPending: false, isError: false };
const hooks = {
  usePrescriptions: () => query,
  useNotifications: () => query,
  usePatientPrescriptions: () => query,
  useDrugCatalog: () => ({ data: { entries: [], specifications: [] }, isLoading: false, isError: false }),
  useCreatePrescription: () => mutation,
  useUpdatePrescription: () => mutation,
  useAdvancePrescription: () => mutation,
  useUndoPrescription: () => mutation,
  useSimulateDelay: () => mutation,
  useAcknowledgeNotification: () => mutation,
  useMarkPatientNotificationsRead: () => mutation,
};

function load(file) {
  if (cache.has(file)) return cache.get(file).exports;
  const module = { exports: {} };
  cache.set(file, module);
  const code = ts.transpileModule(readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  const localRequire = (name) => {
    if (name === "@/hooks/usePrescriptions") return hooks;
    if (name === "@/components/DoctorLayout") return { DoctorLayout: ({ children }) => children };
    if (!name.startsWith("@/")) return require(name);
    const target = resolve(src, name.slice(2));
    return load(
      target +
        (name.startsWith("@/lib/") ||
        name.startsWith("@/constants/") ||
        name.startsWith("@/utils/")
          ? ".ts"
          : ".tsx")
    );
  };
  runInThisContext(`(function(require, module, exports) {${code}\n})`, { filename: file })(localRequire, module, module.exports);
  return module.exports;
}

const render = (name) => renderToStaticMarkup(React.createElement(MemoryRouter, null,
  React.createElement(load(resolve(src, `pages/${name}.tsx`))[name])));

for (const name of ["DoctorDashboardPage", "DoctorNotificationsPage"]) {
  for (const data of [undefined, { prescriptions: [], notifications: [], total_count: 0, unacknowledged_count: 0 }]) {
    query = { data, isLoading: false, isError: true, error: new Error("test-offline"), dataUpdatedAt: 1, refetch() {} };
    const html = render(name);
    assert.match(html, /test-offline/);
    assert.match(html, /重试/);
    assert.doesNotMatch(html, /暂无超时滞留处方|当前筛选条件下暂无处方记录/);
    if (data) assert.match(html, /当前显示旧数据/);
  }
}
query = { data: { prescriptions: [], notifications: [] }, isLoading: false, isError: false };
assert.match(render("DoctorNotificationsPage"), /暂无超时滞留处方/);
query = { isLoading: false, isError: true, error: new Error("test-offline") };
assert.match(render("PatientStatusPage"), /同步失败/);
assert.doesNotMatch(render("PatientStatusPage"), />实时同步</);

const RealDate = globalThis.Date;
for (const [iso, expected] of [["2026-11-26T23:30:00Z", "2026-11-27"], ["2026-11-27T16:30:00Z", "2026-11-28"]]) {
  try {
    globalThis.Date = class extends RealDate { constructor(...args) { super(...(args.length ? args : [iso])); } };
    assert.ok(render("DoctorPrescribePage").includes(`value="${expected}"`));
  } finally {
    globalThis.Date = RealDate;
  }
}
console.log("Page regression checks passed: query failures, cached empty data, success, sync status, Shanghai dates.");
