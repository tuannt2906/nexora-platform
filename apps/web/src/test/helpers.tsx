import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { App } from '../App';
import { SessionProvider } from '../api/context';
import { SESSION_TOKEN, type FakeApi } from './fakeApi';

export const TOKEN_KEY = 'nexora.token';

/** Renders the whole app against a fake API. By default the user is already signed in. */
export function renderApp(api: FakeApi, path = '/', options: { signedIn?: boolean } = {}) {
  if (options.signedIn ?? true) sessionStorage.setItem(TOKEN_KEY, SESSION_TOKEN);
  return render(
    <SessionProvider fetchImpl={api.fetch}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </SessionProvider>,
  );
}
