# The assistant's language model on your own server

The assistant understands its own wordings by rules, without any AI model. A model only helps with free wording: it says "could you squeeze Nora in on Friday around 3" in the assistant's words
("book Nora on Friday at 3"). It never answers a question about a patient, sees no record, stores nothing, and everything it writes is checked against what was said
(`web/lib/assistant/reader.ts`). A person still presses every button that stores something.

This model can run in three places, and no AI company is involved in any of them. (Something else is the conversation with Claude, which goes to Anthropic: `README.md`, "Connecting Claude". A server uses one or the other, not both.)

| Where | What leaves the device | What it needs |
| --- | --- | --- |
| **On the device itself** (build with `NEXT_PUBLIC_READER=device`; the public demo does this) | Nothing | Nothing. Our own small model, about 123 MB, once per browser |
| **A computer in the clinic** | The words, inside the clinic's network | A computer with a graphics card of 8 GB or more, or a recent Mac mini |
| **A private cloud server you rent** | The words, encrypted, to that server | A server with a graphics card, and a signed BAA with the hosting company |

**It is off.** Turning it on in a real clinic, renting or buying anything, and using real patient data each need the owner's decision first. Before real patients, also `README.md`,
"Not covered by code".

## Setting up a server (the same steps in the clinic and in the cloud)

1. A Linux computer with Docker and the graphics card's driver. Its disk is encrypted, and only administrators can sign in.
2. Fetch the model once (Qwen3-4B-Instruct-2507, Apache 2.0, about 2.5 GB) and check it. After that the server needs no internet access:

   ```
   mkdir -p models && curl -L -o models/reader.gguf \
     https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
   sha256sum models/reader.gguf      # write it down, compare it on every new installation
   ```

3. Start it and the lock in front of it (`docs/assistant-server/`): `docker compose up -d`. The model itself has no open port; Caddy in front of it speaks HTTPS and lets in only who knows the key.
4. On the EHR's server:

   ```
   ASSISTANT_MODEL_URL=https://model.clinic.lan      # or the cloud server's address
   ASSISTANT_MODEL_KEY=<the key>                     # openssl rand -hex 32
   ASSISTANT_MODEL_SECONDS=8                         # after that the assistant goes on without it
   ASSISTANT_MODEL_OURS=1                            # production only: you state that the server is the clinic's own, or rented under a signed BAA
   ASSISTANT_MODEL_CA=/etc/ehr/model-root.crt        # only for a certificate that Caddy made itself
   ```

   An address without encryption is refused unless the model runs on the EHR's own machine (`http://localhost:8080`).
   With a certificate that Caddy made itself (`tls internal`), copy its root (`/data/caddy/pki/authorities/local/root.crt` in the `keys` volume) to the EHR's server and name the file in
   `ASSISTANT_MODEL_CA`. Only this one connection trusts it.
5. The web app is built with `NEXT_PUBLIC_ASSISTANT=1`. Nothing else changes: without an answer from the model the assistant does what it did before.

## In the cloud, also

- Sign the hosting company's BAA **before** the first word is sent. Without it a cloud server must not see patient information, encrypted or not.
- Firewall: only the EHR server's address may reach port 443. Set this in the hosting company's own firewall (AWS: "security group"), not in `ufw` on the server: Docker goes around `ufw`.
  Behind such a firewall no public certificate can be fetched, so use `tls internal` and `ASSISTANT_MODEL_CA`; do not open the port to everybody for it.
- Encrypted disk, no swap (`swapoff -a`), no crash dumps: the model keeps the last questions in its memory while it runs.
- No other port is open; administration over the company's own console or a VPN.
- The words can hold a name and a complaint. The server is told to keep no log of them (`--log-disable`, Caddy without an access log); do not switch logging on.

What to expect: of 100 new requests that our own rules do not know, the small model in the browser understood about 31, Qwen3-4B on a server about 43. Neither did anything wrong on 20 sentences that ask for nothing. Without a graphics card one sentence took 2 to 7 seconds.

These files were written and read with care, but not yet started on a real server with a graphics card: only the EHR's side was tested, against the same model on a computer without one.

## What is kept

On a disk, nothing. In its memory the model server keeps the last questions for a while, to answer faster. The EHR's log says only that the model server did not answer, never the words. The words are not in the audit trail either: what the assistant then opens or stores is.
