import * as monaco from 'monaco-editor';
import { loader } from '@monaco-editor/react';
import editorWorker from 'monaco-editor/editor/editor.worker?worker';
import jsonWorker from 'monaco-editor/language/json/json.worker?worker';
import tsWorker from 'monaco-editor/language/typescript/ts.worker?worker';

let initialized = false;

/**
 * Configure @monaco-editor/react to use the locally bundled monaco-editor
 * and Vite-bundled web workers with zero CDN/network requests.
 */
export function ensureLocalMonacoConfigured(): void {
  if (initialized) return;
  initialized = true;

  if (typeof self !== 'undefined') {
    (
      self as unknown as {
        MonacoEnvironment?: { getWorker: (_moduleId: string, label: string) => Worker };
      }
    ).MonacoEnvironment = {
      getWorker(_moduleId: string, label: string) {
        if (label === 'json') {
          return new jsonWorker();
        }
        if (label === 'typescript' || label === 'javascript') {
          return new tsWorker();
        }
        return new editorWorker();
      },
    };
  }

  loader.config({ monaco });
}
