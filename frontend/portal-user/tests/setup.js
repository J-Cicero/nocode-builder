import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach } from 'vitest';
import { cleanup } from '@testing-library/react';

let unhandledErrors = [];

const onUnhandledRejection = (reason) => {
  unhandledErrors.push(reason);
};

beforeEach(() => {
  unhandledErrors = [];
  if (typeof process !== 'undefined' && process.on) {
    process.on('unhandledRejection', onUnhandledRejection);
  }
});

afterEach(() => {
  cleanup();
  if (typeof process !== 'undefined' && process.off) {
    process.off('unhandledRejection', onUnhandledRejection);
  }
  if (unhandledErrors.length > 0) {
    const err = unhandledErrors[0];
    unhandledErrors = [];
    throw new Error(`Unhandled rejection detected during test: ${String(err)}`);
  }
});
