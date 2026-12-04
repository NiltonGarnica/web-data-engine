# Pandas y Polars por dentro

**DataFrame**: tabla con columnas de un tipo cada una.

**Columnar frente a filas**: guardar juntos los valores de una columna permite leer solo las
necesarias, comprimir mejor y operar en bloque. Una base transaccional suele preferir filas.

**Apache Arrow** es un formato columnar *en memoria*, compartido entre herramientas.
**Parquet** es un formato columnar *en disco*, comprimido y con estadísticas por bloque.

| | Pandas | Polars |
|---|---|---|
| Núcleo | Python, C y Cython | Rust |
| Memoria | NumPy o Arrow (aquí, Arrow) | Formato columnar compatible con Arrow |
| Ejecución | Eager | Eager o lazy |
| Hilos | Casi todo en uno | Varios por defecto |
| Índice de filas | Sí | No |
| Optimizador | No | Sí, en lazy |

**Eager**: cada operación se ejecuta al momento. **Lazy**: se describe todo, se optimiza el plan y
se ejecuta una vez.

```python
lazy = PolarsEngine(lazy=True)
datos = lazy.read("x.parquet", "parquet")  # no lee aún
datos = lazy.filter(datos, condiciones)  # no filtra aún
print(lazy.explain(datos))  # muestra el plan
lazy.to_records(datos)  # ahora sí
```

**Predicate pushdown**: filtrar al leer. **Projection pushdown**: leer solo las columnas usadas.
Ambos evitan cargar datos que luego se descartarían.

**Streaming**: procesar por lotes, para datos que no caben en memoria.

**Multihilo**: Polars reparte el trabajo entre núcleos. Con tablas pequeñas, repartir puede costar
más que calcular.

**Nulo y NaN**: nulo es «no hay dato»; NaN es un resultado numérico no válido. Aquí se unifican.
