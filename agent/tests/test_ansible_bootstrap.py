"""Static safety checks for the Dockerized Ansible bootstrap layer."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ANSIBLE_DIR = REPO_ROOT / "ansible"
DOCKERFILE = ANSIBLE_DIR / "docker" / "Dockerfile"
MAKEFILE = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
GITIGNORE = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")


class TestDockerfilePins:
    def test_base_image_is_pinned(self) -> None:
        match = re.search(r"^FROM\s+(\S+)", DOCKERFILE.read_text(encoding="utf-8"), re.M)
        assert match, "Dockerfile has no FROM line"
        image = match.group(1)
        assert ":latest" not in image and ":" in image, image
        assert re.search(r":\d+\.\d+", image), image  # explicit version tag

    def test_base_image_digest_is_pinned(self) -> None:
        match = re.search(r"^FROM\s+(\S+)", DOCKERFILE.read_text(encoding="utf-8"), re.M)
        assert match, "Dockerfile has no FROM line"
        assert "@sha256:" in match.group(1)

    def test_ansible_core_version_is_pinned(self) -> None:
        content = DOCKERFILE.read_text(encoding="utf-8")
        assert re.search(r"ANSIBLE_CORE_VERSION=\d+\.\d+\.\d+", content)
        assert 'ansible-core==${ANSIBLE_CORE_VERSION}' in content

    def test_collections_installed_at_build_time(self) -> None:
        content = DOCKERFILE.read_text(encoding="utf-8")
        assert "requirements.yml" in content
        assert "ansible-galaxy collection install" in content

    def test_no_secrets_in_image(self) -> None:
        content = DOCKERFILE.read_text(encoding="utf-8").lower()
        for forbidden in ("copy secrets", "add secrets", "copy .env", "add .env", "copy . ", "add . "):
            assert forbidden not in content, forbidden

    def test_collection_versions_are_exact_pins(self) -> None:
        content = (ANSIBLE_DIR / "requirements.yml").read_text(encoding="utf-8")
        assert ">=" not in content
        assert "latest" not in content
        for version in ("2.2.2", "5.4.1", "11.4.0"):
            assert f'version: "{version}"' in content

    def test_ssh_client_present_for_proxyjump(self) -> None:
        assert "openssh-client" in DOCKERFILE.read_text(encoding="utf-8")


class TestMakefileAnsibleDocker:
    def test_ansible_targets_use_docker(self) -> None:
        assert "ANSIBLE_DOCKER" in MAKEFILE
        for target in ("ansible-image:", "ansible-check:", "ansible-plan:", "ansible-run:"):
            assert target in MAKEFILE, target

    def test_ssh_agent_forwarded_like_tf_docker(self) -> None:
        assert 'ANSIBLE_SSH_AGENT' in MAKEFILE
        assert "--volume \"$(SSH_AUTH_SOCK):/ssh-agent\"" in MAKEFILE

    def test_run_guarded_by_approve_token(self) -> None:
        assert '$(APPROVE)" != "ansible-run' in MAKEFILE

    def test_image_tag_matches_dockerfile_ansible_version(self) -> None:
        version = re.search(
            r"ANSIBLE_CORE_VERSION=(\d+\.\d+\.\d+)",
            DOCKERFILE.read_text(encoding="utf-8"),
        ).group(1)
        assert f"appsecgate-ansible:{version}" in MAKEFILE


class TestAnsibleConfigSafety:
    def test_known_hosts_is_gitignored_and_accept_new(self) -> None:
        assert "ansible/.known_hosts" in GITIGNORE
        cfg = (ANSIBLE_DIR / "ansible.cfg").read_text(encoding="utf-8")
        assert "UserKnownHostsFile=.known_hosts" in cfg
        assert "StrictHostKeyChecking=accept-new" in cfg

    def test_secrets_stay_gitignored(self) -> None:
        assert "ansible/secrets.yml" in GITIGNORE
        assert "ansible/.env" in GITIGNORE
