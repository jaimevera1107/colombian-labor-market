# Formalidad sectorial territorial de ICML

`icml update` genera `sectoral_informality/informalidad.sector_departamental.csv` en la
entrega. La base vigente guarda una copia con el mismo nombre. Este producto
complementa, no reemplaza, los ocho productos originales. El campo `status`
es `ICML_ESTIMATE_NOT_OFFICIAL`: una serie mantenida por ICML, no una cifra
oficial del DANE. El manifiesto
registra su SHA-256, la versión del modelo, el hash de la referencia de
entrenamiento y las brechas contra H9 y H16; `icml verify` vuelve a calcular
los cierres usando los archivos entregados.

**Alcance:** 33 territorios, mes a mes desde enero de 1993, para los universos
GEIH y censal por separado. Son 12 grupos analíticos, con un puente a partir
de las ramas de H16, y un residual `SIN_MAPEO`; no son resultados oficiales
ni estimaciones a cuatro dígitos de CIIU. Los conteos se expresan en personas
y las tasas en proporción 0–1. Una tasa se deja vacía solo si no hay ocupados.
Se marcan por separado la retropolación, extrapolación territorial y los
períodos posteriores al último año de entrenamiento.

**Operación mensual:** el mismo par de anexos GEIH (mercado laboral y empleo
informal/seguridad social). El bloque lee las salidas locales de H9 y H16
después de aplicar la regla de años congelados. Conserva los ocupados por
grupo del puente H16 y reparte formales e informales con un modelo congelado
y un ajuste de log-odds por territorio-mes. El cierre debe respetar ambos
productos dentro de 0,001 personas. No lee Drive ni microdatos y no entrena
el nuevo modelo al actualizar. Se congela el historial hasta el último año
anclado; los meses del año abierto pueden revisarse, como en H9/H16. En una
instalación que ya esté al día sin este producto, `icml update` puede
generarlo al mismo corte a partir de los ocho CSV vigentes verificados.
La actualización también puede reemitir al mismo corte una entrega con la
clasificación anterior. Los conteos, tasas y banderas históricas se preservan;
las entregas anteriores conservan sus archivos, etiquetas y verificabilidad.

## Recalibración opcional

Guardar el agregado fuera de los anexos mensuales, por ejemplo en
`inputs/sectoral_informality/annual_reference.csv` (una referencia agregada,
no microdatos). Usar un solo registro por año, DIVIPOLA y grupo en la vista
de 12 grupos, ruta `LEGACY_MAS_DANE_SIN_MAPEO`, vintage
`MARCO2018_ANUAL_DANE`. Campos: `dpto, anio, agrupacion, sector, correlativa,
vintage, estado, ocupados, formales, informales, sin_clasificar,
tasa_informal_pct, n, n_efectiva_kish, cobertura_ei_pct`. La tasa de entrada
va en porcentaje 0–100. Conservar el residual y el estado de muestra pequeña
en el agregado original; no son observaciones del modelo. H9 debe cubrir
los 12 meses de cada año de entrenamiento.

```text
python tools/train_sectoral_informality.py --annual-reference inputs/sectoral_informality/annual_reference.csv --h9 datos/2_procesamiento/vigente/informalidad.departamentos.csv --version 1.1.0-candidate --output model_candidate.json
```

El comando crea un candidato separado. Evaluar años y territorios retenidos,
documentar revisiones, y solo entonces promover el JSON en
`src/icml/sectoral/data/sectoral_informality_v1.json`. Un cambio que revise
valores de años congelados requiere una reconstrucción explícita. Si no se
recalibra, el modelo existente sigue operando con el mismo par de anexos.
