# Team database access

How to give someone at MsingiAI the ability to edit Voicera's data, without
handing them every org's API keys along with it.

Production data lives in **MongoDB Atlas**. The backend reads a
`mongodb+srv://` string from `MONGODB_URI`, set as an environment variable on
the `voicera-backend` and `voicera-voice-server` Render services
(`render.yaml`). Everything below happens in the Atlas console at
cloud.mongodb.com; none of it is in this repository.

## The rule: never share `MONGODB_URI`

That string is the application's credential. Sharing it means you cannot tell
who changed what, and you cannot remove one person's access without rotating
the secret and redeploying both services. Every person gets their own Atlas
login and their own database user.

## What is actually in the database

| Collection | Holds | Safe to hand out? |
| --- | --- | --- |
| `AgentConfig` | Agent personas, prompts, tool schemas, `caller_identity` | Yes |
| `KnowledgeDocuments` | Uploaded knowledge base documents and ingest status | Yes |
| `HelloTractorMvpRequests` | Demo farmer requests saved by the agent | Yes |
| `HelloTractorMvpEscalations` | Demo escalations saved by the agent | Yes |
| `CallLogs` | Call transcripts and recordings metadata | Read only |
| `Campaigns`, `Audience`, `PhoneNumber` | Outbound campaign data and numbers | Read only |
| `Integrations` | **every org's OpenAI API key, in plaintext** | **No** |
| `UserTable` | Accounts and password hashes | **No** |
| `Members` | Org membership and roles | **No** |

`Integrations.api_key` is stored unencrypted - see
`get_openai_api_key_for_org` in `app/services/integration_service.py`, which
reads it straight off the document. Anyone with read access to that collection
has every customer's OpenAI key. This is the reason the role below is scoped
rather than a plain `readWrite` on the database.

## Grant 1: Atlas console access

Lets someone browse and edit documents in the Data Explorer UI.

Atlas → **Organization → Access Manager → Invite User**, then assign a
*project* role:

- **Project Data Access Read/Write** for people editing agent data.
- **Project Data Access Read Only** for people debugging production.
- Not Project Owner, unless they need to manage billing, cluster tiers, or
  other users.

The project role governs the UI. It does not replace the database user below,
which is what `mongosh` and Compass authenticate with.

## Grant 2: A scoped database user

Atlas → **Database Access → Custom Roles → Add New Custom Role**. Name it
`voiceraAgentEditor`, on database `voicera`:

| Collection | Actions |
| --- | --- |
| `AgentConfig` | `find`, `insert`, `update`, `remove` |
| `KnowledgeDocuments` | `find`, `insert`, `update`, `remove` |
| `HelloTractorMvpRequests` | `find`, `insert`, `update`, `remove` |
| `HelloTractorMvpEscalations` | `find`, `insert`, `update`, `remove` |
| `CallLogs` | `find` |
| `Campaigns`, `Audience`, `PhoneNumber` | `find` |

Collections not listed are not readable at all. That is deliberate: in
MongoDB, a role grants only what it names, so `Integrations`, `UserTable`, and
`Members` stay invisible without having to be denied explicitly.

Equivalent definition via the Atlas Admin API, if you would rather script it:

```json
{
  "roleName": "voiceraAgentEditor",
  "actions": [
    {
      "action": "FIND",
      "resources": [
        { "db": "voicera", "collection": "AgentConfig" },
        { "db": "voicera", "collection": "KnowledgeDocuments" },
        { "db": "voicera", "collection": "HelloTractorMvpRequests" },
        { "db": "voicera", "collection": "HelloTractorMvpEscalations" },
        { "db": "voicera", "collection": "CallLogs" },
        { "db": "voicera", "collection": "Campaigns" },
        { "db": "voicera", "collection": "Audience" },
        { "db": "voicera", "collection": "PhoneNumber" }
      ]
    },
    {
      "action": "INSERT",
      "resources": [
        { "db": "voicera", "collection": "AgentConfig" },
        { "db": "voicera", "collection": "KnowledgeDocuments" },
        { "db": "voicera", "collection": "HelloTractorMvpRequests" },
        { "db": "voicera", "collection": "HelloTractorMvpEscalations" }
      ]
    },
    {
      "action": "UPDATE",
      "resources": [
        { "db": "voicera", "collection": "AgentConfig" },
        { "db": "voicera", "collection": "KnowledgeDocuments" },
        { "db": "voicera", "collection": "HelloTractorMvpRequests" },
        { "db": "voicera", "collection": "HelloTractorMvpEscalations" }
      ]
    },
    {
      "action": "REMOVE",
      "resources": [
        { "db": "voicera", "collection": "AgentConfig" },
        { "db": "voicera", "collection": "KnowledgeDocuments" },
        { "db": "voicera", "collection": "HelloTractorMvpRequests" },
        { "db": "voicera", "collection": "HelloTractorMvpEscalations" }
      ]
    }
  ]
}
```

Then **Database Access → Add New Database User**, one per person, username
matching their real name so the Atlas audit log is readable, with
`voiceraAgentEditor` as their only role.

## The step people miss

Atlas → **Network Access → IP Access List** must contain the person's IP, or
their connection times out with an error that reads like bad credentials. Kenyan
home and mobile connections rarely have a stable address, so plan on adding a
range, or on re-adding an address every so often. Check whether the Atlas Data
Explorer works for them without an entry before adding one: the access list
governs client connections to the cluster, and the console may not need it.

## Prefer local for agent work

Most agent work does not need production at all. `docker-compose.yml` brings up
a local MongoDB, and `RUNNING_LOCALLY.md` documents the full setup.

```bash
docker compose up -d mongodb
```

Seeding a Hello Tractor agent against it touches only `AgentConfig` and
`KnowledgeDocuments`:

```bash
python -m scripts.seed_hello_tractor_mvp --org-id ORG_ID
```

Give someone production access when they need to debug production. For building
and tuning agents, local is faster and carries no risk.

## Editing knowledge documents by hand does not work

`KnowledgeDocuments` in Mongo holds the document record and its status. The
searchable vectors live in **ChromaDB**, in a persistent directory on the
backend host (`CHROMA_BASE_DIR`, defaulting to `rag_system/chroma_data`), not
in Mongo and not in Atlas.

Editing a document's text in Atlas therefore changes what the dashboard shows
and nothing the agent retrieves. To change what the agent knows, re-ingest
through `knowledge_service`, which is what
`scripts/seed_hello_tractor_mvp.py` does. The seed script also guards this
correctly: it re-ingests whenever the file's `source_sha256` changes.

## Offboarding

Removing someone means both grants, and they are in different places:

1. **Database Access** → delete their database user.
2. **Organization → Access Manager** → remove them from the organization.

Deleting only the database user leaves them able to browse and edit data
through the Atlas UI.

## Still open

- `Integrations.api_key` should be encrypted at rest, or moved to a secrets
  manager. Until then, that collection is the reason production access has to
  be scoped by hand rather than granted with a built-in role.
- Atlas database users are not tied to your identity provider. If MsingiAI
  moves to SSO, the console half of this becomes group-managed and only the
  database users stay manual.
