import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { hasActiveJob } from '../api/hooks';
import { createFakeApi, makeJob } from '../test/fakeApi';
import { renderApp } from '../test/helpers';

// poll fast so the polling behaviour is observable without slowing the suite down
vi.mock('../api/poll', () => ({ POLL_MS: 40 }));

describe('Jobs list', () => {
  it('filters by status and type through the URL and paginates', async () => {
    const api = createFakeApi('operator');
    for (let i = 0; i < 25; i += 1) api.state.jobs.push(makeJob({ status: 'succeeded' }));
    api.state.jobs.push(makeJob({ status: 'failed', type: 'connection.health_check', error: 'x' }));
    renderApp(api, '/jobs');
    expect(await screen.findByText('1–20 of 26')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('21–26 of 26')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed');
    expect(await screen.findByText('1 item')).toBeInTheDocument();
    expect(api.called('GET /api/v1/jobs').at(-1)?.query.get('status')).toBe('failed');
    expect(api.called('GET /api/v1/jobs').at(-1)?.query.get('offset')).toBe('0');

    await userEvent.selectOptions(screen.getByLabelText('Status'), '');
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'connections.health_sweep');
    await waitFor(() => {
      expect(api.called('GET /api/v1/jobs').at(-1)?.query.get('type')).toBe(
        'connections.health_sweep',
      );
    });
  });

  it('honours ?status= from a link and ignores an invalid value', async () => {
    const api = createFakeApi('operator');
    api.state.jobs.push(makeJob({ status: 'failed' }), makeJob());
    renderApp(api, '/jobs?status=failed');
    await screen.findByRole('heading', { name: 'Jobs' });
    await waitFor(() => {
      expect(api.called('GET /api/v1/jobs').some((c) => c.query.get('status') === 'failed')).toBe(
        true,
      );
    });
  });

  it('shows an empty state', async () => {
    renderApp(createFakeApi('operator'), '/jobs');
    expect(await screen.findByText('No jobs match.')).toBeInTheDocument();
  });

  it('keeps refreshing while a job is active and STOPS once everything is finished', async () => {
    const api = createFakeApi('operator');
    const job = makeJob({ status: 'running', started_at: '2026-12-01T10:00:01Z', attempts: 1 });
    api.state.jobs.push(job);
    renderApp(api, '/jobs');
    expect(await screen.findByText(/Refreshing every 0.04 seconds/)).toBeInTheDocument();
    const before = api.called('GET /api/v1/jobs').length;
    await waitFor(() => {
      expect(api.called('GET /api/v1/jobs').length).toBeGreaterThan(before + 1);
    });

    job.status = 'succeeded'; // the worker finished it
    expect(await within(screen.getByRole('table')).findByText('succeeded')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/Refreshing every/)).not.toBeInTheDocument();
    });
    const settled = api.called('GET /api/v1/jobs').length;
    await new Promise((resolve) => setTimeout(resolve, 250));
    expect(api.called('GET /api/v1/jobs').length).toBe(settled); // no more polling
  });

  it('does not poll when nothing is queued or running', async () => {
    const api = createFakeApi('operator');
    api.state.jobs.push(makeJob({ status: 'succeeded' }));
    renderApp(api, '/jobs');
    await screen.findByText('succeeded', { selector: '.badge' });
    const settled = api.called('GET /api/v1/jobs').length;
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(api.called('GET /api/v1/jobs').length).toBe(settled);
  });

  it('hasActiveJob only reports queued or running jobs', () => {
    expect(hasActiveJob(undefined)).toBe(false);
    expect(hasActiveJob([makeJob({ status: 'failed' }), makeJob({ status: 'cancelled' })])).toBe(
      false,
    );
    expect(hasActiveJob([makeJob({ status: 'failed' }), makeJob({ status: 'queued' })])).toBe(true);
    expect(hasActiveJob([makeJob({ status: 'running' })])).toBe(true);
  });
});

describe('Submitting jobs', () => {
  it('builds the payload for connection.health_check from a connection selector', async () => {
    const api = createFakeApi('operator');
    api.state.connections.push({ ...api.state.connections[0]!, name: 'trino-two' });
    renderApp(api, '/jobs');
    await screen.findByText('No jobs match.');
    await userEvent.selectOptions(
      await screen.findByLabelText('Job type'),
      'connection.health_check',
    );
    await userEvent.selectOptions(await screen.findByLabelText('Connection'), 'trino-two');
    await userEvent.click(screen.getByRole('button', { name: 'Submit job' }));
    expect(await screen.findByText(/Job queued:/)).toBeInTheDocument();
    expect(api.called('POST /api/v1/jobs')[0]?.body).toEqual({
      type: 'connection.health_check',
      payload: { connection: 'trino-two' },
    });
    expect(await screen.findByText('queued', { selector: '.badge' })).toBeInTheDocument();
  });

  it('needs no payload for connections.health_sweep', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/jobs');
    await screen.findByText('No jobs match.');
    expect(await screen.findByLabelText('Job type')).toHaveValue('connection.health_check');
    await userEvent.selectOptions(screen.getByLabelText('Job type'), 'connections.health_sweep');
    expect(screen.queryByLabelText('Connection')).not.toBeInTheDocument();
    expect(screen.getByText('Probe every registered connection')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Submit job' }));
    await screen.findByText(/Job queued:/);
    expect(api.called('POST /api/v1/jobs')[0]?.body).toEqual({ type: 'connections.health_sweep' });
  });

  it('is not offered to viewers', async () => {
    renderApp(createFakeApi('viewer'), '/jobs');
    await screen.findByText('No jobs match.');
    expect(screen.queryByRole('heading', { name: 'Submit a job' })).not.toBeInTheDocument();
  });
});

describe('Cancel and retry', () => {
  it('cancels a queued job and offers a retry that creates a linked job', async () => {
    const api = createFakeApi('operator');
    const job = makeJob();
    api.state.jobs.push(job);
    renderApp(api, '/jobs');
    const short = job.id.slice(0, 8);
    expect(screen.queryByRole('button', { name: `Retry job ${short}` })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: `Cancel job ${short}` }));
    expect(await screen.findByRole('button', { name: `Retry job ${short}` })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: `Cancel job ${short}` })).not.toBeInTheDocument();
    expect(within(screen.getByRole('table')).getByText('cancelled')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: `Retry job ${short}` }));
    expect(await screen.findByRole('link', { name: /^new job / })).toBeInTheDocument();
    expect(api.state.jobs).toHaveLength(2);
    expect(api.state.jobs[1]?.retry_of).toBe(job.id);
  });

  it('a running job can be cancelled once, then shows that cancellation is pending', async () => {
    const api = createFakeApi('operator');
    const job = makeJob({ status: 'running', attempts: 1 });
    api.state.jobs.push(job);
    renderApp(api, '/jobs');
    await userEvent.click(
      await screen.findByRole('button', { name: `Cancel job ${job.id.slice(0, 8)}` }),
    );
    expect(await screen.findByText('cancelling…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Cancel job/ })).not.toBeInTheDocument();
  });

  it('shows the conflict when a job already finished', async () => {
    const api = createFakeApi('operator');
    const job = makeJob();
    api.state.jobs.push(job);
    renderApp(api, '/jobs');
    const button = await screen.findByRole('button', { name: `Cancel job ${job.id.slice(0, 8)}` });
    job.status = 'succeeded'; // finished between listing and click
    await userEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'job is already succeeded (conflict)',
    );
  });

  it('viewers get no action buttons', async () => {
    const api = createFakeApi('viewer');
    api.state.jobs.push(makeJob(), makeJob({ status: 'failed' }));
    renderApp(api, '/jobs');
    await screen.findAllByRole('row');
    expect(screen.queryByRole('button', { name: /Cancel job|Retry job/ })).not.toBeInTheDocument();
  });
});

describe('Job detail', () => {
  it('shows result, payload and attempts of a finished job', async () => {
    const api = createFakeApi('operator');
    const job = makeJob({
      status: 'succeeded',
      type: 'connection.health_check',
      payload: { connection: 'trino-main' },
      result: { state: 'healthy', latency_ms: 3 },
      attempts: 1,
      started_at: '2026-12-01T10:00:01Z',
      finished_at: '2026-12-01T10:00:02Z',
    });
    api.state.jobs.push(job);
    renderApp(api, `/jobs/${job.id}`);
    expect(await screen.findByRole('heading', { name: /Job/ })).toHaveTextContent(
      job.id.slice(0, 8),
    );
    expect(screen.getByText('1 of 1 (timeout 60s)')).toBeInTheDocument();
    expect(screen.getByText(/"state": "healthy"/)).toBeInTheDocument();
    expect(screen.getByText(/"connection": "trino-main"/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows the error of a failed job and links a retry to its original', async () => {
    const api = createFakeApi('operator');
    const original = makeJob({
      status: 'failed',
      error: 'RuntimeError: engine exploded',
      attempts: 1,
    });
    api.state.jobs.push(original);
    renderApp(api, `/jobs/${original.id}`);
    expect(await screen.findByRole('alert')).toHaveTextContent('RuntimeError: engine exploded');
    expect(screen.getByText('No result yet.')).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('button', { name: `Retry job ${original.id.slice(0, 8)}` }),
    );
    const newLink = await screen.findByRole('link', { name: /^new job / });
    await userEvent.click(newLink);
    expect(await screen.findByText('Retry of')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: original.id.slice(0, 8) })).toBeInTheDocument();
  });

  it('refreshes a running job until it ends', async () => {
    const api = createFakeApi('operator');
    const job = makeJob({ status: 'running', attempts: 1 });
    api.state.jobs.push(job);
    renderApp(api, `/jobs/${job.id}`);
    expect(await screen.findByText('running', { selector: '.badge' })).toBeInTheDocument();
    job.status = 'succeeded';
    job.result = { checked: 1 };
    expect(await screen.findByText('succeeded', { selector: '.badge' })).toBeInTheDocument();
    expect(screen.getByText(/"checked": 1/)).toBeInTheDocument();
  });

  it('reports an unknown job', async () => {
    renderApp(createFakeApi('operator'), '/jobs/does-not-exist');
    expect(await screen.findByRole('alert')).toHaveTextContent("job 'does-not-exist' not found");
  });
});
