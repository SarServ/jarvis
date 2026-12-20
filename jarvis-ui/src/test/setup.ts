/**
 * Общий setup для vitest.
 *
 * Node >= 22 умеет отдавать встроенные глобалы `localStorage` /
 * `sessionStorage` (в Node 25/26 они включены по умолчанию). Без флага
 * `--localstorage-file` такой global бесполезен: чтение возвращает
 * `undefined` и печатает ExperimentalWarning. Поскольку геттер уже
 * определён на `globalThis`, окружение happy-dom не может его перекрыть,
 * и `localStorage.clear()` в тестах падает с `Cannot read properties of
 * undefined`.
 *
 * Ставим обычное in-memory Storage, чтобы набор тестов вёл себя одинаково
 * на любой версии Node. Код приложения обращается только к голым
 * `localStorage` / `sessionStorage`, поэтому достаточно определить их на
 * `globalThis` (и продублировать на `window`, если он есть).
 */

function createStorage() {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? (store.get(key) as string) : null;
    },
    key(index: number) {
      return [...store.keys()][index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
}

function install(name: "localStorage" | "sessionStorage", storage: unknown) {
  const targets: object[] = [globalThis];
  const win = (globalThis as { window?: object }).window;
  if (win && win !== globalThis) targets.push(win);
  for (const target of targets) {
    try {
      Object.defineProperty(target, name, {
        value: storage,
        configurable: true,
        writable: true,
      });
    } catch {
      // В некоторых окружениях глобал неизменяем — молча пропускаем.
    }
  }
}

install("localStorage", createStorage());
install("sessionStorage", createStorage());
