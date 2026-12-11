"""Class 10 Physics curriculum + question bank (original synthetic content).

Written for this demo (not copied from any textbook). Used by the seed script,
the sample-chapter PDF generator and the question-bank MCP tool.
"""

from __future__ import annotations

from typing import TypedDict


class BankQuestion(TypedDict, total=False):
    chapter: str
    topic: str
    qtype: str  # mcq / short / long
    difficulty: str  # easy / medium / hard
    marks: float
    text: str
    options: list[str]
    correct_option: str
    answer_key: str


ELECTRICITY = "Electricity"
LIGHT = "Light - Reflection and Refraction"
MAGNETISM = "Magnetic Effects of Electric Current"
EYE = "The Human Eye and the Colourful World"

PHYSICS_CHAPTERS: dict[str, list[str]] = {
    ELECTRICITY: [
        "Ohm's law",
        "Resistance and resistivity",
        "Series and parallel circuits",
        "Electric power and energy",
        "Heating effect of current",
    ],
    LIGHT: [
        "Laws of reflection",
        "Spherical mirrors",
        "Refraction and refractive index",
        "Lenses and lens formula",
        "Power of a lens",
    ],
    MAGNETISM: [
        "Magnetic field lines",
        "Field due to a current-carrying conductor",
        "Force on a current-carrying conductor",
        "Electromagnetic induction",
    ],
    EYE: [
        "Defects of vision",
        "Refraction through a prism",
        "Dispersion of light",
        "Scattering of light",
    ],
}

TOPIC_TO_CHAPTER = {t: ch for ch, topics in PHYSICS_CHAPTERS.items() for t in topics}

MARKS_BY_TYPE = {"mcq": 2.0, "short": 5.0, "long": 10.0}


def _mcq(topic: str, diff: str, text: str, options: list[str], correct: str, why: str) -> BankQuestion:
    return BankQuestion(
        chapter=TOPIC_TO_CHAPTER[topic], topic=topic, qtype="mcq", difficulty=diff,
        marks=MARKS_BY_TYPE["mcq"], text=text, options=options, correct_option=correct,
        answer_key=why,
    )


def _open(topic: str, qtype: str, diff: str, text: str, key: str) -> BankQuestion:
    return BankQuestion(
        chapter=TOPIC_TO_CHAPTER[topic], topic=topic, qtype=qtype, difficulty=diff,
        marks=MARKS_BY_TYPE[qtype], text=text, answer_key=key,
    )


PHYSICS_QUESTION_BANK: list[BankQuestion] = [
    # ------------------------------------------------------------------ Electricity
    _mcq("Ohm's law", "easy",
         "A 6 V battery drives a current of 2 A through a resistor. What is its resistance?",
         ["A. 12 ohm", "B. 3 ohm", "C. 0.33 ohm", "D. 8 ohm"], "B", "R = V/I = 6/2 = 3 ohm."),
    _open("Ohm's law", "short", "medium",
          "State Ohm's law. Sketch the V-I graph for an ohmic conductor and explain what its slope represents.",
          "V is proportional to I at constant temperature; straight line through origin; slope of V-I graph = R."),
    _open("Ohm's law", "long", "hard",
          "Describe an experiment to verify Ohm's law. Draw the circuit, list the observations you would record and explain how you would conclude the result.",
          "Circuit with cell, key, ammeter in series, voltmeter across resistor, rheostat; record V and I for 4-5 settings; V/I constant -> Ohm's law verified."),
    _mcq("Resistance and resistivity", "medium",
         "If the length of a wire is doubled and its area of cross-section is halved, its resistance becomes:",
         ["A. the same", "B. double", "C. four times", "D. half"], "C", "R = rho*L/A -> (2L)/(A/2) = 4R."),
    _open("Resistance and resistivity", "short", "medium",
          "Define resistivity. Why are alloys such as nichrome used in heating elements instead of copper?",
          "Resistivity = R*A/L, property of material; alloys have high resistivity and do not oxidise easily at high temperature."),
    _open("Resistance and resistivity", "long", "hard",
          "A copper wire of length 2 m and cross-sectional area 1.7 x 10^-6 m^2 has resistivity 1.7 x 10^-8 ohm m. Calculate its resistance. How would the resistance change if a nichrome wire of the same size were used? Explain.",
          "R = rho L/A = 0.02 ohm; nichrome resistivity ~60x higher so resistance much larger."),
    _mcq("Series and parallel circuits", "easy",
         "Three resistors of 2 ohm each are connected in parallel. The equivalent resistance is:",
         ["A. 6 ohm", "B. 2 ohm", "C. 0.67 ohm", "D. 1.5 ohm"], "C", "1/R = 3/2 -> R = 0.67 ohm."),
    _open("Series and parallel circuits", "short", "medium",
          "Give two reasons why household appliances are connected in parallel rather than in series.",
          "Each appliance gets full voltage; independent switching; failure of one does not break others; lower total resistance."),
    _open("Series and parallel circuits", "long", "hard",
          "A 4 ohm and a 6 ohm resistor are connected in series with a 12 V battery, and a 12 ohm resistor is connected in parallel across the 6 ohm resistor. Find the total current drawn and the potential difference across the 4 ohm resistor.",
          "6||12 = 4 ohm; total 8 ohm; I = 1.5 A; V across 4 ohm = 6 V."),
    _mcq("Electric power and energy", "easy",
         "The commercial unit of electrical energy, 1 kWh, equals:",
         ["A. 3.6 x 10^6 J", "B. 3.6 x 10^3 J", "C. 1000 J", "D. 60 J"], "A", "1 kWh = 1000 W x 3600 s."),
    _open("Electric power and energy", "short", "medium",
          "An electric iron rated 1000 W is used for 2 hours daily for 30 days. Calculate the energy consumed and the cost at Rs 6 per unit.",
          "E = 1 kW x 60 h = 60 kWh; cost = Rs 360."),
    _open("Electric power and energy", "long", "hard",
          "Derive the expressions P = VI, P = I^2 R and P = V^2/R. Two bulbs of 60 W and 100 W are rated for 220 V. Which has higher resistance and which glows brighter when connected in series? Justify.",
          "Derivations; R = V^2/P so 60 W bulb has higher R; in series same I so 60 W bulb dissipates more power and glows brighter."),
    _mcq("Heating effect of current", "medium",
         "According to Joule's law, heat produced in a resistor is proportional to:",
         ["A. I", "B. I^2", "C. 1/I", "D. sqrt(I)"], "B", "H = I^2 R t."),
    _open("Heating effect of current", "short", "easy",
          "List three practical applications of the heating effect of electric current.",
          "Electric heater/iron/toaster, electric fuse, filament bulb."),
    _open("Heating effect of current", "long", "medium",
          "Explain how an electric fuse protects a circuit. What property should the fuse wire have? Calculate the heat produced when 2 A flows through a 50 ohm heater for 5 minutes.",
          "Low melting point, appropriate resistance, in series; H = I^2Rt = 4 x 50 x 300 = 60000 J."),
    # ------------------------------------------------------------------ Light
    _mcq("Laws of reflection", "easy",
         "If the angle of incidence on a plane mirror is 35 degrees, the angle between the incident and reflected rays is:",
         ["A. 35 degrees", "B. 55 degrees", "C. 70 degrees", "D. 90 degrees"], "C", "i = r = 35; total 70."),
    _open("Laws of reflection", "short", "easy",
          "State the two laws of reflection and list two characteristics of the image formed by a plane mirror.",
          "i = r; incident ray, normal, reflected ray coplanar; image virtual, erect, same size, laterally inverted."),
    _open("Laws of reflection", "long", "medium",
          "Explain, with a ray diagram, why a plane mirror forms a virtual image that appears as far behind the mirror as the object is in front of it.",
          "Ray diagram with two rays, extend reflected rays backwards; geometry shows equal distances."),
    _mcq("Spherical mirrors", "medium",
         "A concave mirror has a focal length of 15 cm. Its radius of curvature is:",
         ["A. 7.5 cm", "B. 15 cm", "C. 30 cm", "D. 45 cm"], "C", "R = 2f = 30 cm."),
    _open("Spherical mirrors", "short", "medium",
          "Why are convex mirrors used as rear-view mirrors in vehicles? Give two reasons.",
          "Always erect, diminished image; wider field of view."),
    _open("Spherical mirrors", "long", "hard",
          "An object 4 cm tall is placed 20 cm in front of a concave mirror of focal length 12 cm. Find the position, nature and size of the image using the mirror formula.",
          "1/v + 1/u = 1/f, u = -20, f = -12 -> v = -30 cm; m = -v/u = -1.5; image real, inverted, 6 cm."),
    _mcq("Refraction and refractive index", "medium",
         "Light travels from air into glass (n = 1.5). Its speed in glass is approximately:",
         ["A. 3 x 10^8 m/s", "B. 2 x 10^8 m/s", "C. 4.5 x 10^8 m/s", "D. 1.5 x 10^8 m/s"], "B", "v = c/n = 2 x 10^8 m/s."),
    _open("Refraction and refractive index", "short", "medium",
          "State Snell's law of refraction. Why does a pencil partly immersed in water appear bent?",
          "sin i / sin r = constant (n21); light bends away from normal on leaving water so the submerged part appears raised."),
    _open("Refraction and refractive index", "long", "hard",
          "Trace the path of a ray through a rectangular glass slab. Prove that the emergent ray is parallel to the incident ray and explain lateral displacement.",
          "Refraction at two parallel faces with equal and opposite bending; emergent ray parallel; lateral shift depends on thickness, angle and n."),
    _mcq("Lenses and lens formula", "medium",
         "An object is placed at 2F in front of a convex lens. The image is formed:",
         ["A. at F", "B. at 2F, same size", "C. beyond 2F, enlarged", "D. at infinity"], "B", "Object at 2F -> image at 2F, real, inverted, same size."),
    _open("Lenses and lens formula", "short", "medium",
          "Distinguish between a convex and a concave lens with respect to (a) shape, (b) nature of image for a distant object.",
          "Convex thicker at centre, converging, real image at F; concave thinner at centre, diverging, virtual image."),
    _open("Lenses and lens formula", "long", "hard",
          "A convex lens of focal length 10 cm forms a real image twice the size of the object. Find the object and image distances.",
          "m = v/u = -2 -> v = -2u; 1/v - 1/u = 1/f -> u = -15 cm, v = 30 cm."),
    _mcq("Power of a lens", "easy",
         "The power of a convex lens of focal length 50 cm is:",
         ["A. +0.5 D", "B. +2 D", "C. -2 D", "D. +50 D"], "B", "P = 1/f(m) = 1/0.5 = +2 D."),
    _open("Power of a lens", "short", "medium",
          "Define the power of a lens and its SI unit. A lens has power -2.5 D. What type of lens is it and what is its focal length?",
          "P = 1/f, dioptre; concave lens, f = -40 cm."),
    _open("Power of a lens", "long", "hard",
          "Two thin lenses of power +3.5 D and -1.5 D are placed in contact. Find the power and focal length of the combination and state whether it converges or diverges light.",
          "P = +2 D, f = 50 cm, converging."),
    # ------------------------------------------------------------------ Magnetism
    _mcq("Magnetic field lines", "easy",
         "Magnetic field lines outside a bar magnet travel from:",
         ["A. south to north", "B. north to south", "C. centre outward", "D. they do not exist outside"], "B", "Field lines emerge from N and enter S outside the magnet."),
    _open("Magnetic field lines", "short", "medium",
          "Why do two magnetic field lines never intersect? What does the closeness of field lines indicate?",
          "Field has unique direction at a point; closer lines mean stronger field."),
    _open("Magnetic field lines", "long", "medium",
          "Describe an activity using iron filings and a compass to plot the magnetic field around a bar magnet. State three properties of magnetic field lines.",
          "Activity description; closed curves, never intersect, density shows strength."),
    _mcq("Field due to a current-carrying conductor", "medium",
         "The magnetic field inside a long current-carrying solenoid is:",
         ["A. zero", "B. uniform", "C. maximum at the ends", "D. circular"], "B", "Inside a solenoid the field is nearly uniform."),
    _open("Field due to a current-carrying conductor", "short", "medium",
          "State the right-hand thumb rule. How does the field around a straight conductor change with distance and current?",
          "Thumb along current, fingers curl along field; field increases with current, decreases with distance."),
    _open("Field due to a current-carrying conductor", "long", "hard",
          "Explain how a solenoid can be used to make an electromagnet. Compare an electromagnet with a permanent magnet (any three points).",
          "Soft iron core inside solenoid; field strength controllable, temporary, polarity reversible vs permanent."),
    _mcq("Force on a current-carrying conductor", "medium",
         "Fleming's left-hand rule gives the direction of:",
         ["A. induced current", "B. force on a current-carrying conductor", "C. magnetic field of a magnet", "D. electric field"], "B", "Left-hand rule = motor rule."),
    _open("Force on a current-carrying conductor", "short", "hard",
          "A current-carrying conductor placed in a magnetic field experiences a force. On what factors does this force depend and when is it maximum?",
          "Depends on current, field strength, length, angle; maximum when conductor perpendicular to field."),
    _open("Force on a current-carrying conductor", "long", "hard",
          "Explain the principle and working of an electric motor with a labelled diagram, including the role of the split-ring commutator.",
          "Force on conductor in field; coil rotates; commutator reverses current every half turn for continuous rotation."),
    _mcq("Electromagnetic induction", "medium",
         "A current is induced in a coil when:",
         ["A. a magnet is kept still inside it", "B. the magnetic field through it changes", "C. it is made of copper", "D. it is connected to a battery"], "B", "Changing magnetic flux induces current."),
    _open("Electromagnetic induction", "short", "medium",
          "State Fleming's right-hand rule. Give one device that works on electromagnetic induction.",
          "Thumb motion, forefinger field, middle finger induced current; electric generator."),
    _open("Electromagnetic induction", "long", "hard",
          "Describe an experiment with a coil, galvanometer and bar magnet to show electromagnetic induction. How do the speed and direction of the magnet affect the deflection?",
          "Moving magnet induces current; faster motion -> larger deflection; reverse direction -> opposite deflection."),
    # ------------------------------------------------------------------ Human eye
    _mcq("Defects of vision", "easy",
         "Myopia (near-sightedness) is corrected using a:",
         ["A. convex lens", "B. concave lens", "C. bifocal lens", "D. cylindrical lens"], "B", "Concave lens diverges rays so image forms on retina."),
    _open("Defects of vision", "short", "medium",
          "What is hypermetropia? State two causes and how it is corrected.",
          "Far point fine, near point farther; eyeball too short or focal length too long; convex lens."),
    _open("Defects of vision", "long", "hard",
          "A myopic person cannot see beyond 80 cm. Calculate the focal length and power of the corrective lens and draw ray diagrams of the defect and its correction.",
          "f = -80 cm, P = -1.25 D; diagrams."),
    _mcq("Refraction through a prism", "medium",
         "When light passes through a glass prism, it bends:",
         ["A. away from the base", "B. towards the base", "C. not at all", "D. back along its path"], "B", "Ray deviates towards the base."),
    _open("Refraction through a prism", "short", "medium",
          "Draw a ray diagram of light passing through a triangular prism and mark the angle of deviation.",
          "Incident, refracted, emergent rays; angle between incident and emergent extended = deviation."),
    _open("Refraction through a prism", "long", "medium",
          "Explain why a prism produces deviation while a glass slab does not, using ray diagrams.",
          "Non-parallel refracting faces in prism; parallel faces in slab cancel deviation."),
    _mcq("Dispersion of light", "easy",
         "In the spectrum formed by a prism, the colour deviated the most is:",
         ["A. red", "B. yellow", "C. green", "D. violet"], "D", "Violet has the highest refractive index in glass."),
    _open("Dispersion of light", "short", "medium",
          "What is dispersion of white light? Why do different colours deviate by different angles?",
          "Splitting into VIBGYOR; refractive index differs with wavelength."),
    _open("Dispersion of light", "long", "hard",
          "Explain the formation of a rainbow in terms of dispersion, refraction and internal reflection in raindrops, with a diagram.",
          "Refraction on entry, internal reflection, refraction on exit; dispersion separates colours; observer with sun behind."),
    _mcq("Scattering of light", "medium",
         "The sky appears blue because:",
         ["A. blue light is absorbed", "B. shorter wavelengths scatter more", "C. the ocean reflects blue", "D. red light scatters more"], "B", "Rayleigh scattering is stronger for short wavelengths."),
    _open("Scattering of light", "short", "medium",
          "Why do danger signals use red light? Why does the sun appear reddish at sunrise and sunset?",
          "Red scatters least, visible from far; long path through atmosphere scatters out blue."),
    _open("Scattering of light", "long", "medium",
          "Explain the Tyndall effect with two everyday examples and describe how the size of particles affects the colour of scattered light.",
          "Scattering by colloidal particles; sunbeam in a dusty room, forest canopy; fine particles scatter blue, larger particles scatter white."),
]

# Fixed paper patterns for the seeded historical Physics exams (5 MCQ x2 + 4 short x5 + 2 long x10 = 50)
SEEDED_PHYSICS_EXAMS = [
    {
        "id": "EXM-PHY10-UT1",
        "title": "Class 10 Physics - Unit Test 1",
        "exam_type": "unit_test",
        "date": "2026-07-20",
        "chapters": [ELECTRICITY, MAGNETISM],
    },
    {
        "id": "EXM-PHY10-UT2",
        "title": "Class 10 Physics - Unit Test 2",
        "exam_type": "unit_test",
        "date": "2026-09-14",
        "chapters": [LIGHT, EYE],
    },
    {
        "id": "EXM-PHY10-MID",
        "title": "Class 10 Physics - Mid-Term Examination",
        "exam_type": "mid_term",
        "date": "2026-11-16",
        "chapters": [ELECTRICITY, LIGHT, MAGNETISM, EYE],
    },
]

SUBJECTS = {
    "PHY": "Physics",
    "CHE": "Chemistry",
    "MAT": "Mathematics",
    "BIO": "Biology",
    "ENG": "English",
}
