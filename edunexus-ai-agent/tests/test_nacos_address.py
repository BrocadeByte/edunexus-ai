import pytest

from app.core.nacos_config import NacosSettings


# 验证继承的 Nacos 主机端口地址会补齐协议，并正确处理已有协议、尾部斜线和空值。
@pytest.mark.parametrize("address,expected", [
    ("192.168.150.101:8848", "http://192.168.150.101:8848"),
    (" http://nacos.local:8848/ ", "http://nacos.local:8848"),
    ("https://nacos.local:8848", "https://nacos.local:8848"),
    ("", ""),
])
def test_nacos_address_supports_inherited_host_port(address, expected, monkeypatch):
    monkeypatch.setenv("NACOS_SERVER_ADDR", address)
    settings = NacosSettings(_env_file=None, nacos_enabled=False)
    assert settings.nacos_server_addr == expected
