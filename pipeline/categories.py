"""
Category tags per indicator + US-content detection, used to enforce the feed
diversity constraints from docs/chart-selection-rules.md:
  - no more than 15% of cards from any single category
  - US content targeted at 20-30% (most users are US-based)
  - every other single country capped at ~10%
"""

# indicator_code -> category. Categories:
# economics, health, demographics, tech, climate, environment, education,
# food, conflict, space, society.
INDICATOR_CATEGORY = {
    # --- economics ---
    "BEA_PCPI": "economics",
    "BLS_UNEMP_RATE": "economics",
    "BLS_LFPR": "economics",
    "BLS_EMP_POP": "economics",
    "EUROSTAT_HICP": "economics",
    "EUROSTAT_UNEMP": "economics",
    "OECD_CPI_INFL": "economics",
    "OECD_UNE_RATE": "economics",
    "gdp-per-capita-worldbank": "economics",
    "NY.GDP.PCAP.CD": "economics",
    "SL.UEM.TOTL.ZS": "economics",
    "SI.POV.DDAY": "economics",
    "FP.CPI.TOTL.ZG": "economics",
    "NE.TRD.GNFS.ZS": "economics",
    "EG.ELC.ACCS.ZS": "economics",   # electricity access = development
    # --- health ---
    "CDC_LIFE_EXP": "health",
    "CDC_OVERDOSE": "health",
    "EUROSTAT_LIFE_EXP": "health",
    "life-expectancy": "health",
    "SP.DYN.LE00.IN": "health",
    "child-mortality": "health",
    # WHO/IHME-sourced health charts (non-commercial; included in the free app)
    "share-of-adults-who-smoke": "health",
    "maternal-mortality": "health",
    "suicide-rate-who-mdb": "health",
    "total-alcohol-consumption-per-capita-litres-of-pure-alcohol": "health",
    "share-of-adults-defined-as-obese": "health",
    "SH.DYN.MORT": "health",
    "SH.STA.MMRT": "health",
    "SH.XPD.CHEX.GD.ZS": "health",
    "EN.GHG.CO2.PC.CE.AR5": "climate",
    # --- demographics ---
    "population": "demographics",
    "population-by-age-group": "demographics",
    "CENSUS_POP": "demographics",
    "SP.URB.TOTL.IN.ZS": "demographics",
    "SP.DYN.TFRT.IN": "demographics",
    "SP.POP.TOTL": "demographics",
    # --- tech ---
    "number-of-internet-users": "tech",
    "mobile-cellular-subscriptions-per-100-people": "tech",
    "research-spending-gdp": "tech",
    "IT.NET.USER.ZS": "tech",
    "IT.CEL.SETS.P2": "tech",
    # --- climate (energy + emissions) ---
    "EIA_CO2_STATE": "climate",
    "electricity-generation": "climate",
    "share-electricity-low-carbon": "climate",
    "co2-emissions-per-capita": "climate",
    "nuclear-energy-generation": "climate",
    # --- environment ---
    "forest-area-as-share-of-land-area": "environment",
    "AG.LND.FRST.K2": "environment",
    "ER.LND.PTLD.ZS": "environment",
    # --- education ---
    "cross-country-literacy-rates": "education",
    "mean-years-of-schooling-long-run": "education",
    "SE.ADT.LITR.ZS": "education",
    # --- food ---
    "FAO_FOOD_SUPPLY": "food",
    "daily-per-capita-caloric-supply": "food",
    # --- conflict ---
    "deaths-in-state-based-conflicts-by-region": "conflict",
    # --- space ---
    "yearly-number-of-objects-launched-into-outer-space": "space",
    # --- society (gender, crime, relationships, social life) ---
    "share-of-women-in-parliament": "society",
    "VC.IHR.PSRC.P5": "society",
    "divorces-per-1000-people": "society",
    # GSS social-behaviour metrics (religion, happiness, sex, trust, socializing)
    "GSS_NEVER_ATTEND": "society",
    "GSS_VERY_HAPPY": "society",
    "GSS_NO_SEX_PARTNER": "society",
    "GSS_TRUST": "society",
    "GSS_SEE_FRIENDS": "society",
}

# Sources whose data is entirely US-domestic (national or US states).
US_SOURCES = {"BLS", "BEA", "EIA", "US Census", "CDC (NCHS)", "GSS"}


def category_for(indicator_code: str) -> str:
    return INDICATOR_CATEGORY.get(indicator_code, "other")


def is_us_row(source: str, country_code, country_name) -> bool:
    """True if the card is US content: a US-domestic source (states/national), or
    the United States as the protagonist in an international source."""
    if source in US_SOURCES:
        return True
    cc = str(country_code).upper()
    if cc in {"USA", "US"}:
        return True
    return str(country_name).strip().startswith("United States")
