# Comparing ICML with DANE: September 2026

The two files shipped for this cutoff are byte-identical to the official
[DANE labor-market annex (30 October 2026)](https://www.dane.gov.co/files/operaciones/GEIH/anex-GEIH-sep2026.xlsx)
and the [DANE informal employment annex (13 November 2026)](https://www.dane.gov.co/files/operaciones/GEIH/anex-GEIHEISS-jul-sep2026.xlsx).
The [labor bulletin](https://www.dane.gov.co/files/operaciones/GEIH/bol-GEIH-sep2026.pdf)
describes the GEIH 2018 sampling framework and its monthly national coverage;
the [informality bulletin](https://www.dane.gov.co/files/operaciones/GEIH/bol-GEIHEISS-jul-sep2026.pdf)
documents the informal employment definition and the rolling reference periods.

## Match the population and frequency first

The GEIH national labor line is anchored to official values where the
same key exists. The month, geography, statistical unit, survey universe and
definition all matter. Do not compare an annual or rolling-quarter figure
with an estimated single month, or an ICML full-territory denominator with a
GEIH denominator. Before 2001, the historical monthly national series is a
reconstruction; it is not unbroken monthly GEIH observation.

ICML's census universe extends the labor estimates to the full territory
using CNPV 2018 adjusted population and projections, including the areas
not covered by GEIH. Some survey coverage is partial historically (e.g.
capital coverage rather than the whole department). The **ten territories
extrapolated by the sectoral formality model are a training distinction**:
Bogotá D.C. and Arauca, Casanare, Putumayo, San Andrés and Providencia,
Amazonas, Guainía, Guaviare, Vaupés and Vichada. That does not imply ten
territories are absent from the survey. See the [census bridge](../census/README.md)
and [sectoral formality methodology](SECTORAL_INFORMALITY.md).

## How the examples were checked

The comparison used the audited ICML 2.7.0 September delivery after adding
the two September annexes. Counts are converted from thousands of persons
in the annex to persons. Relative differences use
`100 × (ICML − DANE) / DANE`. Rate differences are reported in percentage
points, not relative percentages. Figures below are comparisons for this
vintage, not prediction intervals or limits for later deliveries.

| Comparison | Cells or operation | Measured difference |
|:--|:--|:--|
| Monthly national participation, employment and unemployment rates | Labor annex, `Total nacional`, rows 15–17. Join dated nonblank columns with `universe_geih/labor/labor_national_*.csv` on the same month. Use the first national block, not the cabeceras block. | 304 matched monthly observations per rate between January 2001 and September 2026; maximum absolute gap 0.0000513 pp. |
| Six monthly national labor counts | Same sheet, rows 23–28: population, working-age population, labor force, employed, unemployed, outside the labor force. | Maximum absolute gap below 0.05 person; maximum relative gap below 0.000003% across compared entries. |
| Sum of represented department labor estimates vs. published GEIH national, September | Read `gap_published_minus_sum_*` in the national GEIH delivery. This is not the comparison of the displayed national line itself. | The modeled sum was below the published number by 2,785 employed (0.0115%) and 6,723 unemployed (0.3181%). Across the six counts, the largest relative gap was 0.3181%; the largest absolute gap was 24,725 persons outside the labor force (the departmental sum was higher). |
| National informal share, July–September | Informality annex, `Total nacional`, rows 14–16, column BP (Jul–Sep 2026). For ICML, sum the July–September national `informal` and `employed` counts in the GEIH file, then divide. | Annex 54.5129%; ICML 54.3031%; difference −0.2098 pp. |
| National employment by sector, September | Labor annex, `Ocupados TN_T13_rama`, first national block, rows 17–30, column EL. Group ICML `B` and `D_E` before comparison because the annex combines mining and utilities; compare the national GEIH sectoral estimates. | Largest relative gap of the 13 activity groups and residual: agriculture −1.7078% (about 54,421 persons); manufacturing +0.9870% (about 27,373 persons). |
| Manufacturing informal share, July–September | Informality annex, `Ramas de actividad CIIU 4 A.C`, total national, manufacturing rows 18 and 49. Compare with the sum of the GEIH department-sector counts for group `03` over the same three months. | Annex 42.7916%; aggregate of ICML modeled territories 42.2658%; difference −0.5258 pp. This is a national rolling-quarter comparison, not validation against departmental labels. |

No direct official monthly department × sector formality table was available
in these annexes. Use the [DANE methodological documentation and microdata](https://microdatos.dane.gov.co/index.php/catalog/900)
for independent estimation where sample coverage permits, and consult the
[DANE annual departmental release](https://www.dane.gov.co/files/operaciones/GEIH/bol-GEIHDepartamentos-2025.pdf)
for its own domains and periodicity. ICML uses weighted 2021–2025
microdata aggregates to train the formality split, and reconciles sectoral
counts to its own H9 and H16 estimates. An exact internal accounting close
does not certify agreement with official annexes.
