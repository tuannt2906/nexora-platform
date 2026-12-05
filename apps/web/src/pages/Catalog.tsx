import { useState, type SubmitEvent } from 'react';
import { useAuth } from '../api/auth';
import {
  useAllConnections,
  useAssets,
  useCreateAsset,
  useDeleteAsset,
  useUpdateAsset,
} from '../api/hooks';
import {
  ASSET_KINDS,
  type AssetInput,
  type AssetKind,
  type AssetOut,
  type AssetPatch,
} from '../api/types';
import { ConfirmButton } from '../components/ConfirmButton';
import { PAGE_SIZE, Pager } from '../components/Pager';
import { QueryState } from '../components/QueryState';
import { errorMessage } from '../components/errors';
import { parseTags, validateAssetName } from './validation';

function ConnectionSelect({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const connections = useAllConnections();
  return (
    <select
      id={id}
      value={value}
      onChange={(e) => {
        onChange(e.target.value);
      }}
    >
      <option value="">(none)</option>
      {(connections.data?.items ?? []).map((c) => (
        <option key={c.name} value={c.name}>
          {c.name}
        </option>
      ))}
    </select>
  );
}

function CreateForm() {
  const create = useCreateAsset();
  const [name, setName] = useState('');
  const [kind, setKind] = useState<AssetKind>('table');
  const [connection, setConnection] = useState('');
  const [owner, setOwner] = useState('');
  const [description, setDescription] = useState('');
  const [tagText, setTagText] = useState('');
  const [problems, setProblems] = useState<{ name?: string; tags?: string }>({});

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const { tags, invalid } = parseTags(tagText);
    const found: { name?: string; tags?: string } = {};
    const nameProblem = validateAssetName(name);
    if (nameProblem) found.name = nameProblem;
    if (invalid.length > 0) found.tags = `Invalid tag(s): ${invalid.join(', ')}.`;
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    const body: AssetInput = { name: name.trim(), kind, tags };
    if (connection !== '') body.connection = connection;
    if (owner.trim() !== '') body.owner = owner.trim();
    if (description.trim() !== '') body.description = description.trim();
    create.mutate(body, {
      onSuccess: () => {
        setName('');
        setOwner('');
        setDescription('');
        setTagText('');
      },
    });
  }

  return (
    <form onSubmit={submit} className="card form" aria-labelledby="new-asset" noValidate>
      <h2 id="new-asset">Register data asset</h2>
      <label htmlFor="asset-name">Name</label>
      <input
        id="asset-name"
        value={name}
        placeholder="sales.orders"
        aria-invalid={problems.name ? true : undefined}
        aria-describedby={problems.name ? 'asset-name-err' : undefined}
        onChange={(e) => {
          setName(e.target.value);
        }}
      />
      {problems.name ? (
        <p id="asset-name-err" className="field-error">
          {problems.name}
        </p>
      ) : null}
      <label htmlFor="asset-kind">Kind</label>
      <select
        id="asset-kind"
        value={kind}
        onChange={(e) => {
          setKind(e.target.value as AssetKind);
        }}
      >
        {ASSET_KINDS.map((k) => (
          <option key={k} value={k}>
            {k}
          </option>
        ))}
      </select>
      <label htmlFor="asset-connection">Connection</label>
      <ConnectionSelect id="asset-connection" value={connection} onChange={setConnection} />
      <label htmlFor="asset-owner">Owner</label>
      <input
        id="asset-owner"
        value={owner}
        onChange={(e) => {
          setOwner(e.target.value);
        }}
      />
      <label htmlFor="asset-description">Description</label>
      <textarea
        id="asset-description"
        value={description}
        maxLength={2000}
        onChange={(e) => {
          setDescription(e.target.value);
        }}
      />
      <label htmlFor="asset-tags">Tags (space or comma separated)</label>
      <input
        id="asset-tags"
        value={tagText}
        placeholder="gold pii"
        aria-invalid={problems.tags ? true : undefined}
        aria-describedby={problems.tags ? 'asset-tags-err' : undefined}
        onChange={(e) => {
          setTagText(e.target.value);
        }}
      />
      {problems.tags ? (
        <p id="asset-tags-err" className="field-error">
          {problems.tags}
        </p>
      ) : null}
      {create.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(create.error)}
        </p>
      ) : null}
      {create.isSuccess ? (
        <p role="status" className="alert alert-ok">
          Asset registered.
        </p>
      ) : null}
      <button type="submit" className="primary" disabled={create.isPending}>
        {create.isPending ? 'Saving…' : 'Register asset'}
      </button>
    </form>
  );
}

function EditForm({ asset, onDone }: { asset: AssetOut; onDone: () => void }) {
  const update = useUpdateAsset();
  const [owner, setOwner] = useState(asset.owner ?? '');
  const [description, setDescription] = useState(asset.description ?? '');
  const [tagText, setTagText] = useState(asset.tags.join(' '));
  const [connection, setConnection] = useState(asset.connection ?? '');
  const [tagProblem, setTagProblem] = useState<string | undefined>();

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const { tags, invalid } = parseTags(tagText);
    if (invalid.length > 0) {
      setTagProblem(`Invalid tag(s): ${invalid.join(', ')}.`);
      return;
    }
    setTagProblem(undefined);
    const body: AssetPatch = { owner: owner.trim(), description: description.trim(), tags };
    if (connection === '') {
      if (asset.connection !== null) body.clear_connection = true;
    } else {
      body.connection = connection;
    }
    update.mutate({ name: asset.name, body }, { onSuccess: onDone });
  }

  return (
    <form
      onSubmit={submit}
      className="form inline-edit"
      aria-label={`Edit asset ${asset.name}`}
      noValidate
    >
      <label htmlFor={`e-owner-${asset.name}`}>Owner</label>
      <input
        id={`e-owner-${asset.name}`}
        value={owner}
        onChange={(e) => {
          setOwner(e.target.value);
        }}
      />
      <label htmlFor={`e-desc-${asset.name}`}>Description</label>
      <textarea
        id={`e-desc-${asset.name}`}
        value={description}
        onChange={(e) => {
          setDescription(e.target.value);
        }}
      />
      <label htmlFor={`e-tags-${asset.name}`}>Tags</label>
      <input
        id={`e-tags-${asset.name}`}
        value={tagText}
        onChange={(e) => {
          setTagText(e.target.value);
        }}
      />
      {tagProblem ? <p className="field-error">{tagProblem}</p> : null}
      <label htmlFor={`e-conn-${asset.name}`}>Connection</label>
      <ConnectionSelect id={`e-conn-${asset.name}`} value={connection} onChange={setConnection} />
      {update.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(update.error)}
        </p>
      ) : null}
      <span className="actions">
        <button type="submit" className="primary" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      </span>
    </form>
  );
}

function DeleteAction({ name }: { name: string }) {
  const del = useDeleteAsset();
  return (
    <>
      <ConfirmButton
        label="Delete"
        subject={name}
        disabled={del.isPending}
        onConfirm={() => {
          del.mutate(name);
        }}
      />
      {del.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(del.error)}
        </span>
      ) : null}
    </>
  );
}

export function Catalog() {
  const { can } = useAuth();
  const canWrite = can('catalog:write');
  const [draft, setDraft] = useState({ q: '', kind: '', tag: '' });
  const [applied, setApplied] = useState({ q: '', kind: '', tag: '' });
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);

  const filters: { q?: string; kind?: string; tag?: string; limit: number; offset: number } = {
    limit: PAGE_SIZE,
    offset,
  };
  if (applied.q !== '') filters.q = applied.q;
  if (applied.kind !== '') filters.kind = applied.kind;
  if (applied.tag !== '') filters.tag = applied.tag;
  const assets = useAssets(filters);

  function search(event: SubmitEvent) {
    event.preventDefault();
    setApplied({ q: draft.q.trim(), kind: draft.kind, tag: draft.tag.trim().toLowerCase() });
    setOffset(0);
  }

  return (
    <>
      <h1>Data catalog</h1>
      {canWrite ? (
        <CreateForm />
      ) : (
        <p className="muted">Read-only: your role cannot edit assets.</p>
      )}

      <form onSubmit={search} className="filters" role="search" aria-label="Search assets">
        <label htmlFor="f-q">Search</label>
        <input
          id="f-q"
          type="search"
          value={draft.q}
          placeholder="name or description"
          onChange={(e) => {
            setDraft({ ...draft, q: e.target.value });
          }}
        />
        <label htmlFor="f-kind">Kind</label>
        <select
          id="f-kind"
          value={draft.kind}
          onChange={(e) => {
            setDraft({ ...draft, kind: e.target.value });
          }}
        >
          <option value="">All kinds</option>
          {ASSET_KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
        <label htmlFor="f-tag">Tag</label>
        <input
          id="f-tag"
          value={draft.tag}
          onChange={(e) => {
            setDraft({ ...draft, tag: e.target.value });
          }}
        />
        <button type="submit">Search</button>
      </form>

      <QueryState query={assets}>
        {({ items, total }) =>
          items.length === 0 ? (
            <p className="muted">No assets match.</p>
          ) : (
            <>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Kind</th>
                    <th scope="col">Connection</th>
                    <th scope="col">Owner</th>
                    <th scope="col">Tags</th>
                    <th scope="col">Updated (UTC)</th>
                    {canWrite ? (
                      <th scope="col">
                        <span className="visually-hidden">Actions</span>
                      </th>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {items.map((a) => (
                    <tr key={a.name}>
                      <th scope="row">
                        {a.name}
                        {a.description ? <p className="muted small">{a.description}</p> : null}
                        {editing === a.name ? (
                          <EditForm
                            asset={a}
                            onDone={() => {
                              setEditing(null);
                            }}
                          />
                        ) : null}
                      </th>
                      <td>
                        <code>{a.kind}</code>
                      </td>
                      <td>{a.connection ?? '—'}</td>
                      <td>{a.owner ?? '—'}</td>
                      <td>
                        <ul className="chips">
                          {a.tags.map((t) => (
                            <li key={t}>
                              <span className="badge">{t}</span>
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td>
                        <time dateTime={a.updated_at}>{a.updated_at}</time>
                      </td>
                      {canWrite ? (
                        <td className="actions">
                          {editing !== a.name ? (
                            <button
                              type="button"
                              aria-label={`Edit asset ${a.name}`}
                              onClick={() => {
                                setEditing(a.name);
                              }}
                            >
                              Edit
                            </button>
                          ) : null}
                          <DeleteAction name={a.name} />
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pager total={total} offset={offset} onChange={setOffset} />
            </>
          )
        }
      </QueryState>
    </>
  );
}
