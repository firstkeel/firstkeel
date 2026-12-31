# Dev dependencies, which is all a notebook needs; with something the package
# reads data from, the `-runtime` component makes them runtime dependencies too.

from typing import Final

from firstkeel_kit.components.model import Category, Component

# What the package reads its data from - any of them makes the libraries
# runtime dependencies. Polars, pandas and PyArrow read s3:// paths too.
DATA_SOURCES: Final = frozenset({Category.DATABASES, Category.OBJECT_STORAGE})

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="pandas",
        category=Category.DATAFRAMES,
        label="pandas - dataframes with the widest ecosystem",
        package_sets=("pandas",),
    ),
    Component(
        name="pandas-runtime",
        category=Category.DATAFRAMES,
        label="pandas, for the package",
        selected_with=("pandas", DATA_SOURCES),
        package_sets=("pandas_runtime",),
    ),
    Component(
        name="polars",
        category=Category.DATAFRAMES,
        label="Polars - fast dataframes with lazy queries",
        package_sets=("polars",),
    ),
    Component(
        name="polars-runtime",
        category=Category.DATAFRAMES,
        label="Polars, for the package",
        selected_with=("polars", DATA_SOURCES),
        package_sets=("polars_runtime",),
    ),
    Component(
        name="pyarrow",
        category=Category.DATAFRAMES,
        label="PyArrow - Arrow tables and Parquet files",
        package_sets=("pyarrow",),
    ),
    Component(
        name="pyarrow-runtime",
        category=Category.DATAFRAMES,
        label="PyArrow, for the package",
        selected_with=("pyarrow", DATA_SOURCES),
        package_sets=("pyarrow_runtime",),
    ),
)
