## How to configure the SSH Remote Execution module

The actions of this module run arbitrary commands and scripts on remote hosts. Give the account the least privileges it needs, and pin the host keys of every host it connects to.

### Requirements

- The actions connect from where the playbook runs. The remote hosts are usually on a private network, so run the playbooks using this module on an **on-premises playbook runner** that can reach the hosts on their SSH port (22 by default).
- The remote hosts run any SSH server (OpenSSH or another one) that supports `exec` requests.

### Create a dedicated, restricted account

Don't reuse a personal or administrator account. On each remote host:

1. Create a dedicated user, for example `sekoia-playbook`, with no other use:

    ```bash
    sudo useradd --create-home --shell /bin/bash sekoia-playbook
    ```

2. Generate a key pair for this user, on a trusted workstation. Ed25519 is recommended:

    ```bash
    ssh-keygen -t ed25519 -f sekoia-playbook -C "Sekoia.io playbooks"
    ```

    Keep the private key (`sekoia-playbook`) for the module account. RSA and ECDSA (NIST P-256, P-384, P-521) keys are also supported, in OpenSSH, PEM (PKCS#1/SEC1) or PKCS#8 format, encrypted or not.

3. Install the public key (`sekoia-playbook.pub`) in `~sekoia-playbook/.ssh/authorized_keys`, with options that restrict what it can do:

    ```
    from="192.0.2.10",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA... Sekoia.io playbooks
    ```

    - `from=` accepts the key only from the address of the playbook runner.
    - `no-port-forwarding`, `no-X11-forwarding`, `no-agent-forwarding` and `no-pty` disable what the actions don't need.
    - If the playbooks only need a fixed set of operations, add `command="/usr/local/bin/sekoia-wrapper"`: the server then runs this wrapper whatever the action sends. The wrapper finds the requested command in `$SSH_ORIGINAL_COMMAND` and can refuse anything not on its allowlist. With a `command=` option, the `Run SSH script` action only works if the wrapper runs the interpreter (the script is sent on its standard input).

4. Grant the user only the rights the playbooks need (file permissions, group membership or narrow `sudo` rules with `NOPASSWD` for specific commands). Avoid unrestricted `sudo`.

Password authentication is also supported, used when no private key is set, but a key restricted as above is safer.

### Get the host key fingerprint

The module checks the host key of each server against the SHA256 fingerprint pinned for that host, like `known_hosts`. It refuses to connect when no fingerprint is pinned for the targeted host, unless `accept_unknown_host_keys` is enabled (insecure, for tests only).

Get the fingerprint from a trusted machine, preferably on the host itself:

```bash
# On the host
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub

# Or over the network, from a machine on a trusted network
ssh-keyscan -t ed25519 <host> | ssh-keygen -lf -
```

Both print a line such as `256 SHA256:Lq3pZ... root@host (ED25519)`: copy the `SHA256:...` part. If the server may offer another key type to the module, pin that key's fingerprint too, separated with a comma (`ssh-keyscan -t rsa,ecdsa,ed25519 <host> | ssh-keygen -lf -` lists them all).

If you run an action with no fingerprint pinned, it fails and its error shows the fingerprint the server presented. Check it against the host before pinning it.

### Configure the account

| Field | Description |
|---|---|
| `host` | Hostname or IP address of the default target |
| `port` | SSH port, 22 by default. The same port is used for every host |
| `username` | The dedicated user, e.g. `sekoia-playbook` |
| `private_key` | The private key, including the `BEGIN`/`END` lines |
| `passphrase` | Passphrase of the private key, if it is encrypted |
| `password` | Password, used only when no private key is set |
| `host_key_fingerprint` | Fingerprint(s) of the host key of `host` |
| `allowed_hosts` | Other hosts the actions may target, each with its own fingerprint(s) (see below) |
| `accept_unknown_host_keys` | Accept any host key for a host with no pinned fingerprint. Leave disabled |
| `connect_timeout` | Connection timeout, in seconds (15 by default, at least 1) |

### Target several hosts

By default the actions run on the account's `host`. To let a playbook choose another host through the `host` argument of the actions, add the host to `allowed_hosts`, with the fingerprint of its own key:

```json
[
  {"host": "web-01.example.internal", "host_key_fingerprint": "SHA256:Lq3pZ..."},
  {"host": "10.0.4.12", "host_key_fingerprint": "SHA256:9fXk2..."}
]
```

- An action whose `host` argument is neither the account's `host` nor in `allowed_hosts` is refused. Hosts are compared case-insensitively, but as written: `web-01` and `web-01.example.internal` are different entries, and so are a hostname and its IP address.
- A fingerprint is only accepted for the host it is set on. The key of one host is never accepted for another one, so whoever controls one allowed host can't impersonate the others.
- The same credentials are used on every host: deploy the dedicated user and its public key on each of them.

When a hostname resolves to several addresses, the module tries them in turn until one accepts the connection, within `connect_timeout`.

### Actions

- **Run SSH command** runs a command line and returns its standard output, standard error and exit code.
- **Run SSH script** sends a multi-line script on the standard input of an interpreter (`/bin/bash -s` by default), so nothing is written to the remote disk.

Both fail when the exit code is not 0, unless `fail_on_error` is disabled. Standard error is returned in the results but kept out of the error message, as it may hold secrets. Each output is truncated to 1 MiB.

#### What the timeout does on the remote host

The `timeout` argument (300 seconds by default, at most 3600) stops the **action**, not necessarily the **remote command**. When it expires, the module closes the SSH connection and the action fails. The SSH server sends no signal to a command started without a terminal: a command that doesn't write to its output (e.g. `sleep 600; touch /tmp/x`, or a script logging to a file) keeps running on the host until it ends. A playbook may then see "timed out" while the command completes, or run it twice if it retries. This is standard SSH behaviour, the same as `ssh host command` with a dropped connection.

If a long command must be killed when it takes too long, wrap it on the remote side with a shorter limit than the action's timeout:

```bash
timeout 280 /usr/local/bin/long-task
```
