"""1.3.1: BitchR looks for a shared instance before it starts Reticulum."""

import socket

from bitchr import shared_instance


def test_endpoint_reads_port_from_reticulum_config(tmp_path, monkeypatch):
    (tmp_path / "config").write_text(
        "[reticulum]\n  shared_instance_port = 40000  # custom\n  shared_instance_type = tcp\n",
        encoding="utf-8")
    assert shared_instance.endpoint(str(tmp_path)) == ("tcp", 40000)
    monkeypatch.setattr(shared_instance.sys, "platform", "darwin")
    assert shared_instance.endpoint(str(tmp_path / "missing")) == ("tcp", 37428)


def test_endpoint_is_abstract_socket_on_linux(tmp_path, monkeypatch):
    (tmp_path / "config").write_text("[reticulum]\n  instance_name = lab\n", encoding="utf-8")
    monkeypatch.setattr(shared_instance.sys, "platform", "linux")
    assert shared_instance.endpoint(str(tmp_path)) == ("unix", "lab")


def test_listening_follows_a_real_listener():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        assert shared_instance.listening(("tcp", port), timeout=1.0) is True
    finally:
        srv.close()
    assert shared_instance.listening(("tcp", port), timeout=1.0) is False
