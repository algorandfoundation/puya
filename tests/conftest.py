import os
from collections.abc import Iterable
from random import randbytes

import algokit_utils as au
import pytest
from _pytest.mark import ParameterSet
from algokit_algod_client.exceptions import UnexpectedStatusError

from puya import log
from tests.utils import get_test_cases
from tests.utils.deployer import Deployer
from tests.utils.lsig_sim import (
    ALGOD_SERVER_ENV,
    ALGOD_TOKEN_ENV,
    DISPENSER_MNEMONIC_ENV,
    get_future_dispenser,
)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    # parametrize `test_case: PuyaTestCase` based on test cases in examples and test_cases dirs
    if "test_case" in metafunc.fixturenames:
        # only parametrize if not already parametrized
        mark = metafunc.definition.get_closest_marker("parametrize")
        if not mark or "test_case" not in mark.args[0]:
            params = [
                ParameterSet.param(
                    test_case,
                    marks=[pytest.mark.slow] if test_case.name == "stress_tests" else [],
                )
                for test_case in get_test_cases()
            ]
            metafunc.parametrize("test_case", params, ids=lambda t: t.id)


@pytest.fixture(autouse=True, scope="session")
def _setup_logging() -> None:
    # configure logging for tests
    # note cache_logger should be False if calling configure_logging more than once
    log.configure_logging(
        min_log_level=log.LogLevel.info,
        cache_logger=False,
        reconfigure_stdio=False,
    )


@pytest.fixture
def deployer(localnet: au.AlgorandClient, account: au.AddressWithSigners) -> Deployer:
    return Deployer(localnet=localnet, account=account)


@pytest.fixture(scope="session")
def algod_client() -> Iterable[au.AlgodClient]:
    config = au.ClientManager.get_default_localnet_config("algod")
    algod = au.ClientManager.get_algod_client(config)
    yield algod
    algod.close()


@pytest.fixture(scope="session")
def kmd_client() -> Iterable[au.KmdClient]:
    config = au.ClientManager.get_default_localnet_config("kmd")
    kmd = au.ClientManager.get_kmd_client(config)
    yield kmd
    kmd.close()


@pytest.fixture(scope="session")
def localnet_clients(algod_client: au.AlgodClient, kmd_client: au.KmdClient) -> au.AlgoSdkClients:
    return au.AlgoSdkClients(algod=algod_client, kmd=kmd_client)


@pytest.fixture(scope="session")
def account(localnet_clients: au.AlgoSdkClients) -> au.AddressWithSigners:
    # retrieving localnet dispenser is slow so cache for session
    # reuse localnet_clients to avoid creating unclosed connections
    return au.AlgorandClient(localnet_clients).account.localnet_dispenser()


@pytest.fixture
def localnet(
    localnet_clients: au.AlgoSdkClients, account: au.AddressWithSigners
) -> au.AlgorandClient:
    # algorand client is stateful, so create a new instance each test
    localnet = au.AlgorandClient(localnet_clients)
    localnet.account.set_signer_from_account(account)
    return localnet


@pytest.fixture(scope="session")
def future_algod() -> Iterable[au.AlgodClient]:
    """Algod client of the future-consensus network, see scripts/future_net/README.md"""
    missing = [
        name for name in (ALGOD_TOKEN_ENV, DISPENSER_MNEMONIC_ENV) if not os.environ.get(name)
    ]
    if missing:
        pytest.skip(f"future network not configured, unset: {', '.join(missing)}")
    server = os.environ.get(ALGOD_SERVER_ENV, "http://localhost:4101")
    config = au.AlgoClientNetworkConfig(server=server, token=os.environ[ALGOD_TOKEN_ENV])
    algod = au.ClientManager.get_algod_client(config)
    try:
        try:
            protocol = algod.status().last_version
        except Exception as ex:
            pytest.skip(f"future network at {server} is unreachable: {ex}")
        if protocol != "fnet6":
            pytest.skip(f"network at {server} runs protocol {protocol}, not fnet6")
        yield algod
    finally:
        algod.close()


@pytest.fixture(scope="session")
def future_has_p384_ec(future_algod: au.AlgodClient) -> bool:
    # type tracking is disabled, as it would otherwise reject ec_add on an empty stack
    probe = b"#pragma version 14\n#pragma typetrack false\nec_add P384"
    try:
        future_algod.teal_compile(probe)
    except UnexpectedStatusError as ex:
        if ex.status_code != 400:  # only a rejected program indicates a missing capability
            raise
        return False
    return True


@pytest.fixture(autouse=True)
def _skip_unsupported_avm14_ec(request: pytest.FixtureRequest) -> None:
    # the probe fixture is only requested for marked tests, so others never touch the network
    if request.node.get_closest_marker("avm14_ec") and not request.getfixturevalue(
        "future_has_p384_ec"
    ):
        pytest.skip("network lacks P384 ec_ ops")


@pytest.fixture
def future_localnet(future_algod: au.AlgodClient) -> au.AlgorandClient:
    # algorand client is stateful, so create a new instance each test
    return au.AlgorandClient(au.AlgoSdkClients(algod=future_algod))


@pytest.fixture
def future_dispenser(future_localnet: au.AlgorandClient) -> au.AddressWithSigners:
    """Funded account of the future-consensus network, registered with `future_localnet`"""
    return get_future_dispenser(future_localnet)


@pytest.fixture(scope="session")
def asset_a(localnet_clients: au.AlgoSdkClients, account: au.AddressWithSigners) -> int:
    localnet = au.AlgorandClient(localnet_clients)
    localnet.account.set_signer_from_account(account)
    return _create_asset(localnet, account, "a")


@pytest.fixture(scope="session")
def asset_b(localnet_clients: au.AlgoSdkClients, account: au.AddressWithSigners) -> int:
    localnet = au.AlgorandClient(localnet_clients)
    localnet.account.set_signer_from_account(account)
    return _create_asset(localnet, account, "b")


def _create_asset(
    localnet: au.AlgorandClient, account: au.AddressWithSigners, asset_unit: str
) -> int:
    result = localnet.send.asset_create(
        au.AssetCreateParams(
            sender=account.addr,
            total=10_000_000,
            decimals=0,
            default_frozen=False,
            asset_name=f"asset {asset_unit}",
            unit_name=asset_unit,
            note=randbytes(8),
        )
    )
    return result.asset_id
