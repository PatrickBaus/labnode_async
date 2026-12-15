[![pylint](https://github.com/PatrickBaus/labnode_async/actions/workflows/pylint.yml/badge.svg)](https://github.com/PatrickBaus/labnode_async/actions/workflows/pylint.yml)
[![tests](https://github.com/PatrickBaus/labnode_async/actions/workflows/tests.yml/badge.svg)](https://github.com/PatrickBaus/labnode_async/actions/workflows/tests.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/PatrickBaus/labnode_async/python-coverage-comment-action-data/endpoint.json)](https://github.com/PatrickBaus/labnode_async/tree/python-coverage-comment-action-data)
[![PyPI](https://img.shields.io/pypi/v/labnode_async)](https://pypi.org/project/labnode_async/)
![PyPI - Python Version](https://img.shields.io/pypi/pyversions/labnode_async)
![PyPI - Status](https://img.shields.io/pypi/status/labnode_async)
[![License: GPL v3](https://img.shields.io/badge/License-GPL%20v3-blue.svg)](LICENSE)
[![code style](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
# LabNode
This is the Python3 asyncio API library for the [Labnode](https://github.com/TU-Darmstadt-APQ/Labnode_PID) system.

The library is fully type-hinted.

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

## Contents

- [Documentation](#documentation)
- [Setup](#setup)
- [Usage](#usage)
- [Versioning](#versioning)
- [Authors](#authors)
- [License](#license)

<!-- END doctoc -->

## Documentation
The full documentation can be found on GitHub Pages:
[https://patrickbaus.github.io/labnode_async/](https://patrickbaus.github.io/labnode_async/). I use the
[Numpydoc](https://numpydoc.readthedocs.io/en/latest/format.html) style for documentation and
[Sphinx](https://www.sphinx-doc.org/en/master/index.html) for compiling it.

## Setup
To install the library in a virtual environment (always use venvs with every project):

```bash
python3 -m venv env  # virtual environment, optional
source env/bin/activate
pip install labnode-async
```

## Usage
This library makes use of asynchronous context managers to hide all connection related stuff and
also handle cleanup. By the way: Context managers are great!

Connect to the remote endpoint, and it will automatically enumerate the Labnode and create the correct device.
```python
from labnode_async import IPConnection, PidController

# Create a device and start coding
async with IPConnection("192.168.0.2") as device:
    # The device class matches the id reported by the Labnode. Check it to use its specific functions.
    if isinstance(device, PidController):
        # Add your code here
        ...
```

Every device class names its type: `device_identifier()` returns the `DeviceIdentifier` reported by the Labnode, e.g.
`DeviceIdentifier.PID`, and `device_name()` a human-readable name, e.g. `"PID Controller"`. Both are class methods, so
they can be called on the class as well as on a device. `function_ids()` returns the enum of the function ids of the
device type, e.g. `PidFunctionID`; its getters (`GET_*`) are the values, that `get_by_function_id()` reads.

`device_factory.devices` lists the supported device classes, a read-only mapping of their `DeviceIdentifier` to the
class:
```python
from labnode_async.device_factory import device_factory

for identifier, device in device_factory.devices.items():
    getters = [member.name for member in device.function_ids() if member.name.startswith("GET_")]
    print(identifier, device.device_name(), getters)
```

See [examples/](/examples/) for more working examples.

## Versioning
I use [SemVer](http://semver.org/) for versioning. For the versions available, see the
[tags of this repository](../../tags).

The version is not stored in the source code. It is taken from the git tag by
[setuptools-scm](https://setuptools-scm.readthedocs.io/) when the package is built. To release a new version, publish a
GitHub release with a new tag, e.g. `0.17.0`. This builds the package as version 0.17.0 and uploads it to PyPI. Commits
after a tag get a development version like `0.17.1.dev3`.

For development, install the package in editable mode, which also generates `labnode_async/_version.py`:
```bash
pip install -e .[dev]
```

## Authors
* **Patrick Baus** - *Initial work* - [PatrickBaus](https://github.com/PatrickBaus)

## License
This project is licensed under the GPL v3 license - see the
[LICENSE](LICENSE) file for details.
