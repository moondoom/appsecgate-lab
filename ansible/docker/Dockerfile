# Pinned Ansible controller image for the range bootstrap (stage H0).
# Mirrors the Terraform approach: no local Ansible installation, the repo
# and the forwarded SSH agent socket are mounted at run time.
# No secrets are baked into the image (see ansible/secrets.yml, gitignored).
#
# Build (from the repository root):  make ansible-image
# The image is local-only; it is never pushed.
#
# Base image is pinned by version and digest.
FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0

# Pinned ansible-core; collections come from ansible/requirements.yml.
ARG ANSIBLE_CORE_VERSION=2.17.7

# openssh-client: controller-side ssh/scp incl. ProxyJump through the
# forwarded agent socket. rsync: ansible.posix.synchronize runs on the
# controller (this container) for the detector role.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-client rsync \
    && rm -rf /var/lib/apt/lists/*

# ProxyJump subconnections spawn a separate ssh that does NOT inherit
# command-line -o options, so the per-repo known-hosts must come from global
# config: accept-new here, absolute path (repo is mounted at /workspace).
RUN printf 'Host *\n    UserKnownHostsFile /workspace/ansible/.known_hosts\n    StrictHostKeyChecking accept-new\n' \
      > /etc/ssh/ssh_config.d/99-lab.conf

RUN pip install --no-cache-dir "ansible-core==${ANSIBLE_CORE_VERSION}"

COPY requirements.yml /tmp/requirements.yml
# Install into the system-wide collections path so the image works when
# run as an arbitrary uid with HOME=/tmp (same pattern as TF_DOCKER).
RUN ansible-galaxy collection install -r /tmp/requirements.yml \
      -p /usr/share/ansible/collections \
    && rm /tmp/requirements.yml

WORKDIR /workspace/ansible
CMD ["ansible-playbook", "--version"]
