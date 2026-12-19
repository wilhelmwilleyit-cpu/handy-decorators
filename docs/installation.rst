Installation
============

Requirements
------------

- Python **3.10 or newer**
- No runtime dependencies (pure stdlib)

Install from PyPI
-----------------

.. code-block:: bash

   pip install handy-decorators-zmey

Verify it worked:

.. code-block:: python

   >>> import handy
   >>> handy.__version__
   '0.3.0'

Install from source
-------------------

.. code-block:: bash

   git clone https://github.com/your-username/handy-decorators
   cd handy-decorators-zmey
   pip install -e .

Optional: development tools
---------------------------

The test suite is **self-contained** — no pytest, no hypothesis, no anything:

.. code-block:: bash

   python smoke_tests.py
   # → ALL PASSED: 61/61

If you want the linters too:

.. code-block:: bash

   pip install --default-timeout=300 ruff mypy
   ruff check .
   mypy handy

Next steps
----------

- :doc:`quickstart` — build your first decorated function in 5 minutes
- :doc:`guide` — deep dive into every decorator