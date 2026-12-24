"""Suggest a question type and disciplines for a request that no route pattern matches.

The cues are English and French words. A suggestion selects no profile, no mode and no authority. A request with
too few cues gives no suggestion.
"""

import re

# A strong term occurs in one discipline only and counts 2. A weak term has other senses and counts 1.
# A term ends with * when other endings are permitted.
DISCIPLINES = {
    "software-engineer": (
        r"cpu|node version|npm|async|await|callback*|pagination|segfault|release build|debug build|unicode|csv|pdf export|export pdf|authentification|authentication|oauth|sso|openapi|grpc|dashboard|monitoring|tableau de bord|rollback|canary|feature flag*|utilisateurs?|users?|emails?|erreur 50\d|error 50\d|http 50\d|upload*|ligne de commande|command line|langage|programming language|profiler|cleanup script|repo|repository|distributed lock*|verrous distribu[ée]s|file de t[âa]ches|nightly job|en production|production metrics|structured logs|logs structur[ée]s|docker*|conteneur*|invoice*|factures|interface d'administration|schema change|test coverage|coverage tool|(?:la|the|our|in|notre) ci|"
        "source code|codebase|code base|pull request|merge request|demande de fusion|unit test*|integration test*|test unitaire*|api|rest api|sql|"
        "database|base de donn[ée]es|query plan|race condition*|null pointer|stack trace|exception*|microservice*|monolith*|"
        "endpoint*|backend|frontend|front-end|back-end|kubernetes|docker|container image*|message queue|file de messages|"
        r"refactor*|compiler|compilateur|python|java|javascript|typescript|rust|golang|c\+\+|git|ci pipeline|deadlock*|"
        "memory leak|fuite m[ée]moire|json|http|postgres*|sqlite|redis|kafka|websocket*|garbage collector|idempoten*|"
        "optimistic lock*|pessimistic lock*|verrou optimiste|verrou pessimiste|fuseau*|timezone*|time zone*|utc|load test|test de charge|supervision|login handler|web service|service web|serveur web|web server|webhook*|cron job|regex|logiciel*|software",
        "code|bug*|crash*|deploy*|d[ée]ploi*|server*|serveur*|cache|cron|latency|latence|retry|timeout*|time out|times out|thread*|"
        "module*|librar*|biblioth[èe]que|index|schema|sch[ée]ma|migration|request*|requ[êe]te*|worker*|branch|commit*|"
        "script*|app|application|log*|service*|microseconds|version*|function|fonction|class|d[ée]pendance*|dependenc*|parser|build|"
        "t[âa]ble*|colonne*|column*|ligne*|row*|file|fichier*|export|import|permission*|job|race|parse*|parseur|client*|session*|token*|config*|stream*|synchro*|refresh|startup|orders|commandes|base|tests?|local|online|offline|internal|internes"),
    "mechanical-engineer": (
        "fatigue (?:crack|life|test|estimate|failure)|en fatigue|heat sink|dissipateur|piston*|flywheel|volant d'inertie|gas strut|hinge*|charni[èe]re*|linear rail|linear guide|guidage lin[ée]aire|compression spring|interference fit|keyed joint|pulley*|poulie*|idler|pressure relief|flow meter|d[ée]bitm[èe]tre|limite [ée]lastique|yield strength|essai de traction|tensile test|hardness|duret[ée]|friction coefficient|coefficient de frottement|pied [àa] coulisse|caliper|machine [àa] mesurer|anodis*|powder coat*|peinture poudre|filetage|thread pitch|grippe|gasket|v[ée]rin*|carter|crank*|levage|punch press|heat treatment|traitement thermique|pump curve|"
        "gearbox*|r[ée]ducteur*|gear*|engrenage*|roulement*|bolt preload|preload|pr[ée]charge|flange*|bride*|crankshaft|vilebrequin|"
        "conveyor*|convoyeur*|hydraulic*|hydraulique*|pneumatic*|pneumatique*|lubrica*|lubrifi*|graissage|torque wrench|"
        "couple de serrage|centrifugal pump|pompe*|impeller|compressor*|compresseur*|camshaft|shaft*|spindle|broche|"
        "heat exchanger|[ée]changeur|fatigue crack|keyway|clavette|coupling*|accouplement|o-ring*|joint torique|machining|usinage|"
        r"test bench|spring rate|raideur|couple mesur[ée]|nm|palier*|boiler*|chaudi[èe]re*|bearing temperature|ball bearing*|roller bearing*|worn seal|press fit|ajustements? (?:serr[ée]|glissant|incertain|libre|tournant|avec jeu|[a-z]{1,2}\d)*|al[ée]sages?|clearance fit",
        "bearing*|pump*|valve*|vanne*|bolt*|boulon*|vis|screw*|belt*|courroie*|torque|couple|vibrat*|rpm|tr/min|motor*|moteur*|"
        "seal*|joint*|axle|arbre|ajustements?|spring*|ressort*|clearance|jeu|tolerance*|wear|usure|machine*|mechanical|m[ée]canique*|"
        "press|presse|weld*|soudure*|leak*|fuite*|cylinder*|v[ée]rin*|chain|friction|frottement|steel|acier|brass|laiton|fan|ventilateur|"
        "lever|levier|bras|thermique|thermal|housing|bo[îi]tier|inox|stainless|aluminium|aluminum|nylon|lid|bore|bar|l/min|mpa|material|alloy|alliage|wear|s'use|rig|frame|supplier|travel|plate|bracket"),
    "electronics-engineer": (
        "buck|scope|rise time|en veille|standby current|routage|ground loop|boucle de masse|r[ée]gulateur|datasheet indique|voltage regulator|r[ée]gulateur de tension|"
        "pcb|circuit imprim[ée]|microcontroller*|microcontr[ôo]leur*|decoupling|d[ée]couplage|i2c|spi bus|bus spi|bus can|can bus|uart|adc|"
        "mosfet*|op-amp|op amp|ampli op|amplificateur op[ée]rationnel|capacitor*|condensateur*|resistor*|r[ée]sistance de tirage|"
        "pull-up|oscilloscope*|firmware|fpga|ldo|buck converter|solder*|brasure|crystal oscillator|quartz|sensor board|"
        r"schematic*|3\.3 ?v|5 ?v rail|inductor*|bobine|diode*|transistor*|electronic*|[ée]lectronique*",
        "board*|carte*|sensor*|capteur*|rail|noise|bruit|signal*|voltage|tension|antenna|antenne|radio|clock|horloge|battery|"
        "batterie|led*|chip*|puce*|ripple|ondulation|amplifier|amplificateur|bus|circuit*|mv|khz|mhz|"
        "datasheet|enclosure|power stage|puissance|bench|alimentation|noise"),
    "electrical-engineer": (
        "ups|tgbt|neutral conductor|conducteur neutre|sch[ée]ma (?:it|tn|tt)|emergency lighting|[ée]clairage de secours|clamp meter|pince amp[èe]rem[ée]trique|energy meter|compteur|cable cross section|cos phi|batterie de condensateurs|n[ée]ons|poste [àa] souder|coupure de courant|power outage|solar output|wiring|c[âa]blage|"
        "main breaker|breaker trips|trips the breaker|disjoncteur saute|diff[ée]rentiel saute|circuit breaker*|breaker rating|breaker*|disjoncteur*|switchgear|transformer*|transformateur*|three[- ]phase|triphas[ée]*|"
        "power factor|facteur de puissance|feeder*|busbar*|jeu de barres|tableau [ée]lectrique|electrical panel|kva|kvar|"
        "earth fault|ground fault|d[ée]faut [àa] la terre|differential relay|protection relay|relais de protection|"
        "section des c[âa]bles|cable sizing|cable section|short[- ]circuit current|courant de court-circuit|diff[ée]rentiel|"
        "variable frequency drive|variateur*|contactor*|contacteur*|electrical|power supply|low voltage network|basse tension",
        "cable*|c[âa]ble*|motor*|moteur*|kw|volt*|voltage|amp|amps|amp[èe]re*|electric*|[ée]lectrique*|grid|r[ée]seau|"
        "grounding|earthing|terre|inverter|onduleur|overload|surcharge|harmonic*|harmonique*|panel|starter|d[ée]marreur|"
        "lighting|[ée]clairage|current|courant|office panel|atelier|a load|moteur"),
    "civil-engineer": (
        "manhole*|gravel|access road|parking lot|d[ée]blais|g[ée]om[èe]tre|lev[ée]s? topo*|topograph*|surveyor|land survey|portance|soil report*|eaux us[ée]es|wastewater|regraded|kerb*|curb*|bordure*|ch[âa]teau d'eau|water table|nappe phr[ée]atique|"
        "culvert*|ponceau*|buse|stormwater|eaux pluviales|retaining wall*|mur de sout[èe]nement|embankment*|remblai*|"
        "geotechnical|g[ée]otechnique*|pavement|chauss[ée]e*|asphalt|enrob[ée]*|sewer*|[ée]gout*|assainissement|soil bearing|"
        "bearing capacity of the soil|earthworks|terrassement*|catchment|bassin versant|bassin de r[ée]tention|detention basin|"
        "proctor|borehole*|forage*|drainage|talus|water main",
        "road|route|soil|sol|slope|pente|rain*|pluie*|outlet|bridge|pont|settlement|tassement|manhole|regard|flood*|"
        "inondation*|excavation|trench|tranch[ée]e|runoff|ruissellement|dam|barrage|compact*|"
        "gravel|parking|pooling|plot|parcelle|plateforme|logements|surface"),
    "structural-engineer": (
        r"joist*|solive*|lintel*|linteau*|masonry|ma[çc]onnerie|gable|pignon|chev[êe]tre|tr[ée]mie|mur de refend|descente de charges?|gusset|carottage|core sample|diagonal crack*|fissure [àa] 45|pergola|stair treads|balcon*|balcony|cloison*|partition wall|removed the wall|plancher|floor vibration*|b[ée]ton c\d+|"
        "steel beam|steel column|concrete beam|load[- ]bearing|voile porteur|mur porteur|poutre*|rebar*|ferraillage|armature*|"
        "buckling|flambement|deflection|fl[èe]che|shear wall|punching shear|poin[çc]onnement|bending moment|moment fl[ée]chissant|"
        "eurocode*|load case|cas de charge|roof truss|truss*|ferme de toit|structural|dead load|live load|charge permanente|"
        "charge d'exploitation|post-tension*|moment frame|portique",
        "beam*|column*|poteau*|slab*|dalle*|roof*|toiture|span*|port[ée]e|crack*|fissur*|load*|charge*|concrete|b[ée]ton|"
        "steel|acier|footing|semelle*|foundation*|fondation*|snow|neige|wind|vent|anchor*|ancrage*|percer|rooftop|"
        "wall|mur*|opening|ouverture|timber|bois|m[ée]tal|floor|posts?|sag*|fl[ée]chi*"),
    "architect": (
        r"layout plan|floor layout|combles|sous plafond|ceiling height|loft|puits de lumi[èe]re|skylight|baie vitr[ée]e|grande baie|s[ée]jour|chambre*|bedroom*|bathroom*|mezzanine|escape distance|spaces|espaces|t[2345]|extension plan|plan de \d+ ?m2|toiture deux pans|toit plat|am[ée]nagement|cr[èe]che|holiday flats|dental practice|library on|community library|entr[ée]e c[ôo]t[ée]|"
        "floor plan*|plan d'[ée]tage|fa[çc]ade*|daylight*|lumi[èe]re naturelle|accessible entrance|entr[ée]e accessible|"
        "wheelchair|fauteuil roulant|accessibilit[ée] pmr|pmr|building code|code du b[âa]timent|curtain wall|mur-rideau|circulation space|"
        "open plan|logement*|apartment|floor area|surface habitable|fire escape|issue* de secours|egress|courtyard|atrium|space planning|stairwell|cage d'escalier|architectural",
        "entrance|entr[ée]e|building|b[âa]timent*|window*|fen[êe]tre*|corridor*|couloir*|stair*|escalier*|room*|pi[èe]ce*|"
        "salle*|lobby|hall|site|insulation|isolation|acoustic*|acoustique*|floor|[ée]tage*|ceiling|plafond*|orientation|"
        "house|maison|school|[ée]cole|kitchen|terrain|plan|layout|flat|appartement|jardin|circulation|conversion|upstairs|bureau|office|light"),
    "building-construction-engineer": (
        "flashing|snag list|roof replacement|roof membrane|moisissure*|mould|damp stain|condensation|render|enduit|placo|plasterboard|doublage|terrasse|chimney|insulation|isolant|laine min[ée]rale|embruns|fit out|charpente|site photos|carreaux|tiles|"
        "formwork|coffrage*|shoring|[ée]taiement*|[ée]tai*|scaffold*|[ée]chafaudage*|tower crane|grue [àa] tour|concrete pour*|"
        "pour sequence|coulage|b[ée]tonnage|construction site|chantier*|site logistics|phasage|construction sequence|"
        "screed|chape|carrelage|tiling|insulation|isolation (?:int[ée]rieure|ext[ée]rieure)|planning des lots|lots?|r[ée]novation|renovation|precast|pr[ée]fabriqu[ée]*|curing|cure du b[ée]ton|subcontractor*|sous-traitant*|gros [œo]e?uvre|second [œo]e?uvre|d[ée]coffrage",
        "crane|grue|pour|dalle*|slab*|concrete|b[ée]ton|contractor*|trade*|site|installation|erection|montage|delivery|"
        "livraison*|weather|excavator|pelleteuse|temporary|provisoire*|"
        "roof|toiture|kitchen|winter|hiver|dry|wall|mur|fa[çc]ade|facade|windows|fen[êe]tre*|damp|humide|door|porte"),
    "cad-expert": (
        "sketch goes|draft angle|entretoise*|spacer family|famille de pi[èe]ces|[ée]clat[ée]|nomenclature|bill of materials|parametri[sz]e|screw boss*|tangent constraint|over defined|surcontraint*|pattern feature|section view|vue en coupe|assembly mate*|top down or bottom up|usable solid|scanned mesh|reconstruction [ée]choue|cad mass|export step|sketch|"
        "cad|cao|ifc|step file|fichier step|fillet*|chamfer*|chanfrein*|cong[ée] de raccordement|extrusion|parametric model|"
        "mod[èe]le param[ée]trique|assembly constraint*|solidworks|freecad|autocad|revit|sketch constraint*|esquisse*|3d model|"
        "mod[èe]le 3d|bounding box|dxf|dwg|stl|technical drawing|plan de d[ée]tail|mise en plan|feature tree|arbre de construction",
        "model|mod[èe]le|drawing*|dessin*|geometry|g[ée]om[ée]trie|export*|bracket|[ée]querre|assembly|assemblage|surface*|"
        "part|pi[èe]ce|projection|dimension*|cote*|sketch|support|"
        "configuration*|variante*|variant*|instances|solid*|cong[ée]s|sym[ée]trie|symmetry|mod[eé]l+ing|faces|flange|knob"),
    "simulation-expert": (
        r"shell elements?|solid elements?|axisym[ée]tri\w+|multicorps|multibody|thermal model|calcul non lin[ée]aire|nonlinear|natural frequenc*|fr[ée]quences propres|solvers?|model the welds|predicts|"
        "finite element*|[ée]l[ée]ments finis|fea|fem|cfd|mesh*|maillage*|solver*|solveur*|boundary condition*|"
        "conditions? aux limites|turbulence model|mod[èe]le de turbulence|modal analysis|analyse modale|time step|pas de temps|"
        "convergence study|monte carlo|simulation*|simulated|simul[ée]*|digital twin|jumeau num[ée]rique",
        "converge*|diverge*|residual*|r[ée]sidu*|element*|stress|contrainte*|refine*|raffin*|model|mod[èe]le|peak|validat*|"
        "calcul|2d|3d|contact|iterations|prescribed|raffine|rayonnement|probe|sonde|cuve"),
    "knowledge-base-curator": (
        "base de savoir|fiches? (?:de la base|p[ée]rim[ée]e|par)|une fiche|entries of the base|entr[ée]es de la base|dans la base,? (?:garde|une)|deprecated record*|superseded|synonym list|naming inconsisten*|incoh[ée]rences de nommage|separate claims|passage import[ée]|page reference|glossar*|glossaire*|la base contient|"
        "knowledge base|base de connaissances|ontolog*|taxonom*|thesaurus|th[ée]saurus|glossary entr*|knowledge graph|"
        "graphe de connaissances|controlled vocabulary|vocabulaire contr[ôo]l[ée]", "ingest*|source edition|concept*|synonym*|"
        "duplicate*|doublon*|definition*|d[ée]finition*|term*|provenance|curat*|record*|textbook|"
        "source*|fiche*|entr[ée]es|article|claims|passage*|records?|search|edition|[ée]dition"),
    "research-clerk": (
        "minutes of the|old memo|original|sign[ée]e? du|version sign[ée]e|correspondance avec|l'historique des|scanned boxes|dig out|fetch the|anciens proc[èe]s|design basis document|retrouve la|retrouve le|"
        "locate the|inspection report|commissioning certificate|proc[èe]s verbal|pv de r[ée]ception|certificate|certificat|project archive*|in the archive*|dans les archives|archives du projet|document register|find the (?:latest|last) revision|"
        "test report from|compte rendu de|proc[èe]s-verbal",
        "archive*|revision|r[ée]vision|report|rapport|document*|standard|norme|find|trouve*|retrouve*|locate|datasheet*|"
        "fiche technique|minutes|manual|manuel|notice|look up|cherche*|"
        "memo|bo[îi]tes|anciens?|old|signed|cahier des charges|permis|permit|plans"),
    "independent-technical-reviewer": (
        "ind[ée]pendante? (?:du|de la|de|des)|contr[ôo]le ind[ée]pendant|examen ind[ée]pendant|independent(?:ly)?|second opinion|regard neuf|fresh eyes|avis ext[ée]rieur|revue (?:externe|contradictoire)|en tant que tiers|did not write|je suis l'auteur|contester|challenge (?:the|our|it|my)|without talking to the authors|sans t'appuyer|soutient vraiment|assume nothing|"
        "revue ind[ée]pendante|independent (?:technical )?review*|independent check|second opinion on the (?:calculation|design)|third[- ]party review|"
        "relecture ind[ée]pendante|revue ind[ée]pendante|contre-expertise|avis ind[ée]pendant|v[ée]rification ind[ée]pendante", "independent*|"
        "ind[ée]pendant*|calculation note|note de calcul|calculation*|calcul*|"
        "hazard analysis|analyse de risques|hypoth[èe]ses|assumptions|conclusion*|evidence|preuve*|exigence*|requirement*|dossier*|justification|validation|qualification|report|claims?|chiffres"),
}
# Terms of technical and scientific subjects that have no profile.
OTHER_SUBJECTS = (
    "neuron*|neurone*|synap*|cortex|cortical*|hippocamp*|eeg|fmri|irmf?|spike sorting|electrode*|[ée]lectrode*|working memory|"
    "m[ée]moire de travail|cognitive|cognitif*|cognitive*|reaction time*|temps de r[ée]action|patient*|symptom*|sympt[ôo]me*|"
    "diagnosis|diagnostic*|fever|fi[èe]vre|blood pressure|tension art[ée]rielle|dosage|clinical|clinique*|reaction yield|"
    "rendement|catalyst*|catalyseur*|titration|titrage|reagent*|r[ée]actif*|spectrometer|spectrom[èe]tre|hypothes[ie]s|"
    "hypoth[èe]se*|experiment*|exp[ée]rience contr[ôo]l[ée]e|control group|groupe t[ée]moin|p-value|valeur p|sample size|"
    "test bench|banc d'essai|laborator*|labo|laboratoire|balance|thermometer*|thermom[èe]tre*|clinical trial*|essai randomis[ée]|"
    "cohort*|cohorte|randomi[sz]ed|within[- ]subject*|between[- ]subject*|survey design|questionnaire*|likert|placebo|attention|perception|"
    "memory|m[ée]moire|system|systems|syst[èe]me*|[ée]quipement*|equipment|device*|installation|alarm*|alarme*|taille d'[ée]chantillon|calibrat*|calibr[ée]*|[ée]talonn*|measurement*|mesure*|statistic*|statistique*|participants|stimulus|stimuli|"
    "cell culture*|culture cellulaire|agar|gel bands|yeast|levure|buffer|calcium|chloride|solution|absorbance|spectrophotom*|chromatograph*|pr[ée]cipit[ée]|paillasse|protocol*|protocole*|"
    "concentration|melting point|point de fusion|replicate*|r[ée]plicat*|assay|rats?|mice|souris|labyrinthe|sujets|subjects|survey|respondents|sondage|recall|m[ée]morisation|anaesthetic|anesth[ée]*|"
    r"m[ée]lato\w+|demi-vie|half-life|pr[ée]valence|prevalence|m[ée]ta[- ]analy*|pilot trial|small trial|outcome|double aveugle|blind*|crossover|sleep intervention*|statistical test|test statistique|"
    "drift*|d[ée]rive*|setup|montage|[ée]chantillon*|samples?|observers?|coded|scale|reference weight|dose maximale|pharmacolog*|mmol/l|labs?")
CAUSE = (
    r"\bwhy\b|\bwhat (?:could |can |might |would |is |'s )?(?:be )?(?:the )?caus\w+|\bcaus(?:e|es|ed|ing)\b|\broot cause|\bdiagnos\w*|"
    r"\btroubleshoot\w*|\bdebug\w*|\bwhere (?:do|should|would) (?:i|we) (?:look|start)|\bwhat (?:is|'s) (?:wrong|going on|happening)|"
    r"\bwhat (?:happened|explains)|\bhow come\b|\breasons? (?:for|why|that)\b|\bhow (?:do|can|should|would) (?:i|we|you) (?:find out|trace|isolate|track down)|"
    r"\bpourquoi\b|\bpk\b|\bd['’ ]o[ùu] (?:vient|viennent|peut|provient)|\bcauses?\b|\bqu['’]est[- ]ce qui (?:cause|provoque|explique|peut|fait|cloche|se passe)|"
    r"\bcomment (?:expliquer|diagnostiquer|trouver (?:la cause|l['’]origine))|\bque (?:se passe|faut-il (?:mesurer|v[ée]rifier))|\borigine (?:de|du|des)\b|"
    r"\bpar o[ùu] (?:commencer|chercher)|\bo[ùu] chercher|\bqu['’]est[- ]ce qui ne va pas")
SYMPTOM = (
    r"\bd[èe]s (?:que|qu'|l)|\bas soon as\b|\bevery time\b|\bchaque fois|\bonly (?:when|during|for|on|between|if|after|in)\b|\buniquement (?:en|quand|sur|avec)|\bseulement (?:en|quand|sur|avec)|"
    r"\bevery (?:cold |single )?(?:morning|night|year|spring|winter|month|week)\b|\bune fois sur\b|\b(?:chaque|apr[èe]s chaque|tous les) (?:hiver|matin|nuit|jours|ans)|\bwithin (?:days|weeks)\b|\b(?:off|out) by\b|"
    r"\bblister\w*|\bcrumbl\w+|\bstain\w*|\bsmear\w*|\bcloudy\b|\bdiverges\b|\bconverge pas|\bstale\b|\bsticks?\b|\bbinds?\b|\bwhines?\b|\brings? (?:badly|and)|\brattles?\b|\bleaning\b|\bgrew from\b|\btwice\b|\ben double\b|"
    r"\bstrange\w*|\b[ée]trange\w*|\bclignote\w*|\bscintille\w*|\bjaunit\b|\bs'(?:affaisse|arr[êe]te|use|ex[ée]cute deux)|\bse grippe|\bmoisissure\w*|\bfant[ôo]me|\bartefact|\bfuite m[ée]moire|\bdeadlock|\b[ée]crase les|\bcoupe la|\bperd (?:la|le|les)|\bdiff[ée]rent order|\bit was \d|"
    r"\bkeeps? \w+ing\b|\bfail(?:s|ed|ing|ure)?\b|\bhangs?\b|\bfreez\w+|\bcrash\w*|\bdrops?\b|\bdroops?\b|\boverheat\w*|\bintermittent\w*|"
    r"\bstopped working|\bdoes(?:n['’]t| not) work|\bnot working|\brandomly\b|\bsuddenly\b|\bsince (?:the|we|last|yesterday)|\bafter (?:the|we|last) |"
    r"\bhotter\b|\bslower\b|\bleak(?:s|ing)\b|\btrips?\b|\bvibrat\w+|\bcrack(?:s|ed|ing)\b|\bunexpected\w*|"
    r"\b(?:is|are|got|gets) slow\b|\bjumps?\b|\bwhenever\b|\bnormal ?\?|\bse d[ée]coll\w+|\bse d[ée]forme\w*|\bde temps en temps|\btoute? seule?\b|\brun(?:s|ning) hot\b|\boscillat\w+|\boscillen?t?\b|"
    r"\ben panne\b|\bne (?:marche|fonctionne|d[ée]marre|r[ée]pond) (?:pas|plus)|\bse bloque\w*|\bplante\b|\btombe\b|\bchauffe\w*|\b[ée]choue\w*|\bfuit\b|"
    r"\bpatine\b|\bsaute\w*|\bdisjoncte\w*|\bvibre\w*|\bfissur\w+|\bdepuis\b|\bapr[èe]s (?:le|la|l['’]|un|avoir)|\bal[ée]atoire\w*|\bsoudain\w*|\bintermittent\w*")
DESIGN = (
    r"\bshould (?:we|it|the)\b|(?<!what )(?<!long )(?<!much )(?<!when )(?<!many )\bshould i\b|\bwhich (?:\w+ ){0,3}(?:should|is (?:better|best|safer|cheaper)|would|do|fits|makes)|\bwhich (?:option|one|approach|design)|\bchoos\w+|\bpick\b|\bselect between|"
    r"\bbetter\b|\bversus\b|\bvs\b\.?|\btrade-?offs?\b|\bcompare\b|\bpros and cons\b|\boptions?\b|\balternatives?\b|\bdecide (?:between|on|if)|"
    r"\binstead of\b|\bor (?:keep|use|stay|go|a|an|just|should)\b|\bworth (?:it|switching|moving)|\bprefer\b|\brecommend\w*|\bhow (?:would|should|do) (?:you|we|i) (?:design|size|structure|lay out|dimension)|"
    r"\bfaut-il\b|\bon (?:devrait|doit|part|prend|garde)\b|\bdevrait-on|\bdoit-on|\bvaut-il mieux|\bvaut mieux|\bmieux\b|\bmeilleur\w*|\bchois\w+|\bchoix\b|\bplut[ôo]t\b|\bcompare[rz]?\b|"
    r"\bavantages? et (?:les )?inconv[ée]nients|\bou bien\b|\bau lieu de|\bentre (?:un|une|le|la|l['’]|deux)\b|\bquel(?:le)?s? (?:\w+ ){0,3}(?:choisir|prendre|utiliser|retenir|privil[ée]gier)|\bpeut-on\b|"
    r"\bwhich is worse|\bo[ùu] mettre\b|\bwhich \w+ \w+ (?:is|for)\b|\bquelle taille\b|"
    r"\bvaut il mieux|\bfaut il\b|\bque choisir\b|"
    r"\bquelle (?:solution|option|approche)|\brecommand\w*|\bconseill\w*|\bou (?:un|une|garder|passer|rester)\b")
DISAGREE = (
    r"\bdisagree\w*|\bcontradict\w*|\bconflicting\b|\bdiscrepanc\w+|\bmismatch\w*|\binconsistent\w*|\bdo(?:es)?(?:n['’]t| not) (?:match|agree)|"
    r"\bwhich (?:one|value|number|figure|reading|source|of (?:the two|them|these))\b|\bwhereas\b|\bwhile the\b|\bdiffer\w*\b|\bdifferent (?:value|number|result|figure|reading|peak)\w*|"
    r"\bcontredi\w*|\bcontradictoire\w*|\bdiverge\w*|\b[ée]carts?\b|\bdiff[èée]r\w+|\balors que\b|\btandis que\b|\bne (?:correspond\w*|co[ïi]ncid\w*|sont pas d['’]accord)|"
    r"\b(?:laquelle|lequel|quelle valeur|quel chiffre|quelle mesure|quelle source|[àa] qui se fier|qui croire|qui a raison)\b|\bincoh[ée]ren\w+|\bne (?:donne\w*|disent|trouve\w*) pas (?:la m[êe]me|le m[êe]me|les m[êe]mes|pareil)|\b(?:laquelle|lequel) (?:est|croire|retenir|garder)|"
    r"\bdisagree\b|\bwhich one is\b|\bbut (?:the|our|my|another|i)\b|\bmais (?:le|la|l['’]|les|notre|mon|on)\b")
VALUE_CHOICE = (r"\b(?:which (?:one|value|number|figure|reading|source|of (?:the two|them|these))|who is right|"
                r"laquelle|lequel|quelle valeur|quel chiffre|quelle mesure|qui croire|qui a raison)\b")
QUANTITY = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?\s?(?:%|°|[a-zµΩ]{1,6}\b)?", re.I)
# Two values with a word that sets one beside the other.
MEASURED = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?", re.I)
BESIDE = r"\b(?:and|but|while|yet|vs|versus|against|et|mais|alors|tandis|contre|selon|other|same|m[êe]me)\b|,"
SOURCE = (r"\b(?:says?|states?|gives?|gave|shows?|reads?|reports?|lists?|claims?|datasheet|manual|handbook|standard|supplier|measured|measurements?|calculat\w+|"
          r"predicts?|promises?|suggests?|quoted|installer|scale|sheet|spec|drawings?|study|studies|solvers?|metrics|observers?|thermom\w+|[ée]tudes?|mod[èe]le|thermocouple|littérature|dosages?|contient|dossier|trouve|sort|dit|donne\w*|indique\w*|affiche\w*|annonce\w*|mesur\w+|notice|norme|catalogue|fiche|fournisseur|calcul\w*|essais?|tests?|sources?|papers?|articles?)\b")
# Words of leisure, private life and fiction. They remove the effect of weak terms.
ORDINARY = (
    r"\b(?:novels?|poems?|poetry|songs?|lyrics|movies?|films?|series|actors?|holidays?|vacation|trips? to|travel\w*|recipes?|cook\w*|bak(?:e|ing)|"
    r"cakes?|dinner|lunch|birthday|weddings?|landlord|girlfriend|boyfriend|husband|wife|mother|father|mom|dad|kids?|son|daughter|friends?|cat|dog|football|"
    r"soccer|world cup|guitar|piano|museums?|king|queen|empire|century|war|election|essay|short story|character|metaphor|idiom|expression|jokes?|tattoos?|detective|synonyms?|"
    r"instagram|linkedin|horoscope|garden\w*|hotel|restaurant|bearing in mind|bear in mind|power struggle|social network|"
    r"roman|po[èe]mes?|chansons?|paroles|vacances|voyages?|recettes?|cuisin\w*|g[âa]teau|d[îi]ner|repas|anniversaire|mariage|propri[ée]taire|copine|copain|mari|femme|"
    r"m[èe]re|p[èe]re|enfants?|fils|fille|amis?|amie|chats?|chien|mus[ée]e|roi|reine|si[èe]cle|guerre|[ée]lections?|dissertation|nouvelle fantastique|personnage|"
    r"m[ée]taphore|tatouages?|synonymes?|polici[èe]re?|yoga|camping|soir[ée]e|refrain|couple traverse|mon couple|cover letter|r[ée]visions|running club|friendship|weekend|corv[ée]es|chores|gifts?|cadeaux?|blagues?|jardin|h[ôo]tel|r[ée]seau social|r[ée]seaux sociaux|panne d['’]inspiration|discours|sc[ée]nario|histoire de)\b")

THRESHOLD = 2
# The characters that suggest reads by default, so that the time of the hook stays bounded. A caller can give another count.
MAX_TEXT = 40_000


def _terms(value):
    # A "|" inside a group belongs to its term.
    parts = [part[:-1] + r"\w*" if part.endswith("*") else part for part in re.findall(r"(?:\([^()]*\)|[^|()])+", value)]
    return re.compile(r"(?<![\w-])(?:" + "|".join(sorted(parts, key=len, reverse=True)) + r")(?![\w-])", re.I)


_DISCIPLINES = {role: tuple(_terms(value) for value in groups) for role, groups in DISCIPLINES.items()}
_OTHER = _terms(OTHER_SUBJECTS)
_CAUSE, _SYMPTOM, _DESIGN, _DISAGREE, _SOURCE, _ORDINARY, _VALUE_CHOICE, _BESIDE = (
    re.compile(value, re.I) for value in (CAUSE, SYMPTOM, DESIGN, DISAGREE, SOURCE, ORDINARY, VALUE_CHOICE, BESIDE))


def _found(pattern, text):
    return {match[0].casefold() for match in pattern.finditer(text)}


def disciplines(text):
    """The disciplines with at least two points, the highest first: ID, score and the terms found."""
    rows = []
    for role, (strong, weak) in _DISCIPLINES.items():
        firm = _found(strong, text)
        loose = {term for term in _found(weak, text) if not any(term in other for other in firm)}
        rows.append((2 * len(firm) + len(loose), role, sorted(firm) + sorted(loose), bool(firm)))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return [dict(id=role, score=score, terms=terms, strong=firm) for score, role, terms, firm in rows if score >= THRESHOLD]


def _alternative(text):
    """True for a short request of the form "A or B": a few words on each side of one "or" or "ou"."""
    words = re.findall(r"[\w'-]+", text)
    places = [n for n, word in enumerate(words) if word.casefold() in ("or", "ou")]
    if len(places) != 1 or len(words) > 24:
        return False
    before, after = places[0], words[places[0] + 1:]
    return 1 <= before <= 10 and bool(after) and after[0].casefold() not in (
        "not", "pas", "non", "less", "more", "moins", "plus", "so")


def question_type(text):
    """value, cause, design or None. Two quantities that disagree come first, then a cause, then a choice."""
    if _DISAGREE.search(text) and _VALUE_CHOICE.search(text) or _DISAGREE.search(text) and len(QUANTITY.findall(text)) >= 2 and _SOURCE.search(text):
        return "value"
    if len(MEASURED.findall(text)) >= 2 and _SOURCE.search(text) and _BESIDE.search(text) and not _CAUSE.search(text):
        return "value"
    if _CAUSE.search(text):
        return "cause"
    if _DESIGN.search(text) or _alternative(text):
        return "design"
    if _DISAGREE.search(text) and _SOURCE.search(text):
        return "value"
    return "cause" if _SYMPTOM.search(text) else None


def suggest(text, limit=MAX_TEXT):
    """Suggest from the words of a request. limit=None reads the whole text.

    Return question_type and up to two disciplines, or None for a request without technical terms. For a longer text the
    result is never None: it states the characters read and the total."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("limit must be a positive integer or None")
    found = _suggest(text if limit is None else text[:limit])
    if limit is None or len(text) <= limit:
        return found
    return dict(found or dict(question_type=None, disciplines=[]), characters_read=limit, characters_total=len(text))


def _suggest(text):
    text = text.replace("’", "'")
    found = disciplines(text)
    if _ORDINARY.search(text):
        found = [row for row in found if row["strong"] and row["score"] >= 2 * THRESHOLD]
    other = not _ORDINARY.search(text) and bool(_OTHER.search(text))
    kind = question_type(text)
    # One weak term or one measured quantity opens a question of a known type, but names no discipline.
    if kind and not _ORDINARY.search(text):
        other = other or bool(re.search(r"\d\s?(?:%|°|[a-zµΩ/]{1,6}\b)", text, re.I)) or any(
            weak.search(text) or strong.search(text) for strong, weak in _DISCIPLINES.values())
    if not found and not other:
        return None
    close = [row for row in found if row["score"] >= found[0]["score"] - 1][:2] if found else []
    if kind is None and not close:
        return None
    return dict(question_type=kind, disciplines=[dict(id=row["id"], terms=row["terms"][:4]) for row in close])
