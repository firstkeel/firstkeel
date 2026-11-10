# Dev dependencies, which is all a notebook needs; with a database the
# `-runtime` component makes them runtime dependencies too.

from blueprint_kit.components.model import Category, Component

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
        selected_with=("pandas", "databases"),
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
        selected_with=("polars", "databases"),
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
        selected_with=("pyarrow", "databases"),
        package_sets=("pyarrow_runtime",),
    ),
)
