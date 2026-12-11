"""Original synthetic Class 10 Physics textbook text (written for this demo).

Rendered to PDF by `backend.db.make_samples`. Each chapter is a list of
(section heading, paragraphs). Headings match curriculum topics so retrieval can
cite "chapter / section / page".
"""

from __future__ import annotations

from backend.db.curriculum import ELECTRICITY, EYE, LIGHT, MAGNETISM

TEXTBOOK: dict[str, list[tuple[str, list[str]]]] = {
    ELECTRICITY: [
        ("Ohm's law", [
            "Electric current is the rate of flow of charge through a conductor. If a net charge Q flows "
            "through a cross-section in time t, the current is I = Q / t, measured in amperes (A). A current "
            "of one ampere means one coulomb of charge passes per second.",
            "Charges move only when there is a potential difference between two points. The potential "
            "difference V between two points is the work done to move a unit charge from one point to the "
            "other, V = W / Q, measured in volts (V). A cell maintains a potential difference across its "
            "terminals because of chemical reactions inside it.",
            "Georg Simon Ohm found that for a metallic wire kept at constant temperature, the current through "
            "it is directly proportional to the potential difference across its ends: V is proportional to I, "
            "or V = I R. The constant R is the resistance of the conductor. A graph of V against I for such a "
            "conductor is a straight line through the origin, and its slope equals R.",
            "To verify Ohm's law, connect a cell, a key, an ammeter, a rheostat and a resistor in series, and "
            "connect a voltmeter across the resistor. Change the rheostat setting to get four or five pairs of "
            "readings of V and I. If V / I stays the same for every pair, Ohm's law is verified. A common "
            "mistake is to connect the voltmeter in series, which blocks the current.",
        ]),
        ("Resistance and resistivity", [
            "Resistance is the property of a conductor that opposes the flow of charge. Its SI unit is the "
            "ohm. The resistance of a uniform wire depends on its length L, its area of cross-section A and "
            "the material it is made of: R = rho L / A. The constant rho is the resistivity of the material.",
            "Doubling the length of a wire doubles its resistance, because charges must travel twice as far. "
            "Doubling the area of cross-section halves the resistance, because there are more paths for the "
            "charges. If the length is doubled and the area is halved at the same time, the resistance becomes "
            "four times larger.",
            "Metals such as copper and aluminium have low resistivity and are used for connecting wires. Alloys "
            "such as nichrome have a much higher resistivity, do not oxidise easily at high temperature and are "
            "therefore used in heating elements. Insulators like glass and rubber have very high resistivity.",
        ]),
        ("Series and parallel circuits", [
            "When resistors are connected end to end, they are in series. The same current flows through each "
            "resistor, and the total resistance is the sum: Rs = R1 + R2 + R3. The potential difference of the "
            "supply is shared between the resistors in proportion to their resistances.",
            "When resistors are connected between the same two points, they are in parallel. Each resistor has "
            "the same potential difference across it, and the currents add up. The equivalent resistance is "
            "given by 1/Rp = 1/R1 + 1/R2 + 1/R3, so it is always smaller than the smallest individual resistance.",
            "Household appliances are connected in parallel. Each appliance receives the full mains voltage, "
            "each can be switched on or off independently, and if one appliance fails the others keep working. "
            "In a series arrangement, one broken element would switch everything off.",
            "Worked example: a 6 ohm and a 12 ohm resistor in parallel give 1/Rp = 1/6 + 1/12 = 3/12, so Rp = 4 ohm. "
            "If this combination is in series with a 4 ohm resistor and a 12 V battery, the total resistance is "
            "8 ohm and the current is 1.5 A.",
        ]),
        ("Electric power and energy", [
            "Electric power is the rate at which electrical energy is used: P = V I. Using Ohm's law this can also "
            "be written as P = I squared R or P = V squared / R. The SI unit of power is the watt (W).",
            "The energy used by an appliance is E = P t. Electricity bills use the commercial unit kilowatt-hour "
            "(kWh): one kWh is the energy used by a 1000 W appliance in one hour, which equals 3.6 x 10^6 joules.",
            "Example: a 1000 W iron used for 2 hours a day for 30 days uses 1 kW x 60 h = 60 kWh. At Rs 6 per unit, "
            "the cost is Rs 360. Students often forget to convert watts to kilowatts before multiplying.",
        ]),
        ("Heating effect of current", [
            "When current flows through a resistor, electrical energy is converted into heat. Joule's law of "
            "heating states that the heat produced is H = I squared R t. Heat therefore increases with the square "
            "of the current, directly with resistance and directly with time.",
            "Applications include electric heaters, irons, toasters and filament bulbs. An electric fuse is a short "
            "wire of low melting point connected in series with the circuit. If the current becomes too large, the "
            "fuse wire heats up, melts and breaks the circuit, protecting the appliances.",
        ]),
    ],
    LIGHT: [
        ("Laws of reflection", [
            "Light travels in straight lines and bounces off polished surfaces. The two laws of reflection are: the "
            "angle of incidence equals the angle of reflection, and the incident ray, the normal at the point of "
            "incidence and the reflected ray all lie in the same plane.",
            "A plane mirror forms an image that is virtual, erect, of the same size as the object and laterally "
            "inverted. The image is as far behind the mirror as the object is in front of it. If a ray strikes a "
            "mirror at 35 degrees to the normal, the angle between the incident and reflected rays is 70 degrees.",
        ]),
        ("Spherical mirrors", [
            "A spherical mirror is part of a hollow sphere. In a concave mirror the reflecting surface curves inward; "
            "in a convex mirror it bulges outward. The centre of the sphere is the centre of curvature C, and the "
            "focal length f is half the radius of curvature: f = R / 2.",
            "The mirror formula is 1/v + 1/u = 1/f and the magnification is m = -v/u. Using the New Cartesian sign "
            "convention, distances measured against the incident light are negative. For an object 20 cm in front "
            "of a concave mirror of focal length 12 cm, v = -30 cm, m = -1.5, so the image is real, inverted and enlarged.",
            "Convex mirrors always form virtual, erect and diminished images and give a wide field of view, which is "
            "why they are used as rear-view mirrors in vehicles. Concave mirrors are used in torches, shaving mirrors "
            "and solar furnaces.",
        ]),
        ("Refraction and refractive index", [
            "Refraction is the bending of light when it passes from one medium into another because its speed changes. "
            "Light bends towards the normal when it enters an optically denser medium and away from the normal when it "
            "enters a rarer medium.",
            "Snell's law states that sin i / sin r is constant for a given pair of media. The absolute refractive index "
            "of a medium is n = c / v, where c is the speed of light in vacuum. For glass with n = 1.5, the speed of light "
            "is 3 x 10^8 / 1.5 = 2 x 10^8 m/s.",
            "When light passes through a rectangular glass slab, it bends at both faces by equal and opposite amounts, so "
            "the emergent ray is parallel to the incident ray but shifted sideways. This shift is the lateral displacement.",
        ]),
        ("Lenses and lens formula", [
            "A convex lens is thicker at the centre and converges light; a concave lens is thinner at the centre and "
            "diverges light. Parallel rays meet at the principal focus of a convex lens, forming a real image of a distant object.",
            "The lens formula is 1/v - 1/u = 1/f and the magnification is m = v/u. When an object is at 2F of a convex lens, "
            "the image is formed at 2F on the other side, real, inverted and the same size. A convex lens of focal length "
            "10 cm forms a real image twice the size of the object when u = -15 cm and v = 30 cm.",
        ]),
        ("Power of a lens", [
            "The power of a lens measures its ability to converge or diverge light: P = 1/f, with f in metres. The unit is "
            "the dioptre (D). Convex lenses have positive power and concave lenses negative power.",
            "A lens of focal length 50 cm has power +2 D. A lens of power -2.5 D is concave with focal length -40 cm. When "
            "thin lenses are placed in contact, their powers add: +3.5 D and -1.5 D together give +2 D, a converging "
            "combination of focal length 50 cm. A frequent error is to use focal length in centimetres in P = 1/f.",
        ]),
    ],
    MAGNETISM: [
        ("Magnetic field lines", [
            "A magnet produces a magnetic field around it. Field lines are drawn to show the field: outside a bar magnet "
            "they go from the north pole to the south pole, and inside the magnet from south to north, forming closed loops.",
            "Field lines never intersect, because the field can have only one direction at any point. Where the lines "
            "are closer together the field is stronger. Iron filings sprinkled around a magnet or a compass moved around "
            "it can be used to trace the field lines.",
        ]),
        ("Field due to a current-carrying conductor", [
            "A current in a straight wire produces a magnetic field in concentric circles around the wire. The right-hand "
            "thumb rule gives the direction: if the thumb points along the current, the curled fingers show the field. The "
            "field becomes stronger with more current and weaker farther from the wire.",
            "A solenoid is a long coil of many turns. The field inside a solenoid is nearly uniform, like that of a bar "
            "magnet. Placing a soft iron core inside a solenoid makes an electromagnet, whose strength can be controlled by "
            "the current and which loses its magnetism when the current is switched off.",
        ]),
        ("Force on a current-carrying conductor", [
            "A current-carrying conductor placed in a magnetic field experiences a force. The force is greatest when the "
            "conductor is perpendicular to the field and zero when it is parallel. It increases with the current, the field "
            "strength and the length of conductor in the field.",
            "Fleming's left-hand rule gives the direction of the force: stretch the thumb, forefinger and middle finger at "
            "right angles; the forefinger points along the field, the middle finger along the current, and the thumb gives the "
            "force. An electric motor uses this force to rotate a coil; a split-ring commutator reverses the current every "
            "half turn so the coil keeps turning in the same direction.",
        ]),
        ("Electromagnetic induction", [
            "When the magnetic field through a coil changes, a current is induced in the coil. This is electromagnetic "
            "induction, discovered by Michael Faraday. Moving a magnet towards or away from a coil connected to a galvanometer "
            "makes the needle deflect; a faster movement gives a larger deflection and reversing the motion reverses the deflection.",
            "Fleming's right-hand rule gives the direction of the induced current. Electric generators work on this principle, "
            "converting mechanical energy into electrical energy.",
        ]),
    ],
    EYE: [
        ("Defects of vision", [
            "The human eye focuses light on the retina using a lens whose focal length is adjusted by the ciliary muscles; this "
            "ability is called accommodation. A normal eye sees clearly from about 25 cm to infinity.",
            "In myopia (near-sightedness) a person cannot see distant objects clearly because the image forms in front of the "
            "retina. It is corrected with a concave lens. A person who cannot see beyond 80 cm needs a lens of focal length "
            "-80 cm, that is a power of -1.25 D. In hypermetropia (far-sightedness) near objects are blurred because the image "
            "forms behind the retina; it is corrected with a convex lens.",
        ]),
        ("Refraction through a prism", [
            "A triangular glass prism has two inclined refracting surfaces. A ray passing through it bends towards the base, and "
            "the angle between the incident ray and the emergent ray is the angle of deviation. A glass slab does not deviate "
            "light because its faces are parallel.",
        ]),
        ("Dispersion of light", [
            "White light is a mixture of colours. When it passes through a prism, it splits into a band of colours called a "
            "spectrum (VIBGYOR). This splitting is dispersion. It happens because the refractive index of glass is different for "
            "different colours: violet bends the most and red the least.",
            "A rainbow forms when sunlight is refracted on entering raindrops, reflected inside them and refracted again on "
            "leaving, with dispersion separating the colours. It is seen with the sun behind the observer.",
        ]),
        ("Scattering of light", [
            "Tiny particles in the atmosphere scatter light. Very fine particles scatter shorter wavelengths (blue) much more than "
            "longer wavelengths (red), which is why the clear sky looks blue. At sunrise and sunset light travels a longer path "
            "through the air, the blue is scattered away and the sun looks reddish.",
            "Red light is scattered least, so it can be seen from far away; that is why danger signals are red. The scattering of "
            "light by colloidal particles, such as a sunbeam in a dusty room, is called the Tyndall effect.",
        ]),
    ],
}
