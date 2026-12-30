def pytest_addoption(parser):
    parser.addoption("--exigir-lista", action="store_true", help="falla si no hay PRIVADO")
