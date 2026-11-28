"""Training phrases for the language-ID model: driver-style messages written for this project (not scraped),
plus seeded augmentation (times, numbers, place names, typos, case). Four labels: en, hi, hi-Latn, pa."""
from __future__ import annotations

import random

EN = [
    "Traffic after Shahpura, reaching around {t}", "I am late by {n} minutes", "Any slot after {h}?",
    "Running late, tyre puncture", "I will reach the warehouse at {t}", "Stuck in traffic near the toll plaza",
    "Can I get an earlier dock?", "I am already at the gate", "Is my slot still active?", "What time is my unload?",
    "Truck broke down, mechanic is coming", "I am on time", "Please confirm my booking", "Which dock should I go to?",
    "Heavy rain on the highway, will be late", "Origin released me late", "Need to leave before {t}",
    "How long will unloading take?", "My ETA is {t}", "Sorry, delayed due to loading", "Show me options",
    "Can someone call me?", "I want to talk to the coordinator", "Reached the yard, waiting for a dock",
    "Late by one hour", "Road closed, taking diversion", "Reefer unit is fine, arriving {t}", "Thanks, ok confirmed",
    "Is there any slot this evening?", "Police checking at the border, delay", "Fuel stop, back in {n} minutes",
    "Where do I park?", "Can you move my slot to {t}?", "I can come tomorrow morning", "Driver change, new ETA {t}",
]
HI_LATN = [
    "Shahpura ke baad traffic hai, {t} tak pahunch jaunga", "Main {n} minute late hoon", "{h} baje ke baad koi slot hai?",
    "Tyre puncture ho gaya, late ho jayega", "Gaadi kharab ho gayi, mistri aa raha hai", "Main gate pe khada hoon",
    "Mera slot abhi bhi chalu hai kya?", "Unloading kitne baje hogi?", "Bhai jaldi dock mil jayega kya?",
    "Barish bahut hai, der ho jayegi", "Loading late hui, isliye der hai", "Mujhe {t} se pehle nikalna hai",
    "Ek ghanta late hoon", "Rasta band hai, doosre raste se aa raha hoon", "Main time pe hoon", "Booking confirm kar do",
    "Kaunse dock pe jaana hai?", "Koi mujhe call kar sakta hai?", "Coordinator se baat karni hai",
    "Yard mein pahunch gaya, dock ka intezaar hai", "Toll pe lambi line hai", "Shaam ko koi slot milega?",
    "Thoda late ho jaunga yaar", "Abhi {n} minute mein pahunchta hoon", "Theek hai, confirm", "Kal subah aa sakta hoon",
    "Driver badal gaya, naya ETA {t}", "Mera slot {t} kar do", "Police checking chal rahi hai, der lagegi",
    "Petrol pump pe ruka hoon, {n} minute", "Gadi kahan lagani hai?", "Jaipur pahunchne mein {n} minute lagenge",
    "nahi aa paunga time pe", "kya option hai mere liye", "haan wahi wala slot chahiye",
]
HI = [
    "शाहपुरा के बाद ट्रैफिक है, {t} तक पहुँचूँगा", "मैं {n} मिनट लेट हूँ", "{h} बजे के बाद कोई स्लॉट है?",
    "टायर पंक्चर हो गया", "गाड़ी खराब हो गई है", "मैं गेट पर हूँ", "क्या मेरा स्लॉट अभी भी चालू है?",
    "अनलोडिंग कितने बजे होगी?", "बारिश की वजह से देर होगी", "मुझे {t} से पहले निकलना है", "एक घंटा लेट हूँ",
    "बुकिंग पक्की कर दो", "किस डॉक पर जाना है?", "कोई मुझे कॉल कर सकता है?", "मैं समय पर हूँ",
    "यार्ड में पहुँच गया हूँ", "शाम को कोई स्लॉट मिलेगा?", "ठीक है, पक्का", "रास्ता बंद है",
]
PA = [
    "ਸ਼ਾਹਪੁਰਾ ਤੋਂ ਬਾਅਦ ਟ੍ਰੈਫਿਕ ਹੈ, {t} ਤੱਕ ਪਹੁੰਚਾਂਗਾ", "ਮੈਂ {n} ਮਿੰਟ ਲੇਟ ਹਾਂ", "{h} ਵਜੇ ਤੋਂ ਬਾਅਦ ਕੋਈ ਸਲਾਟ ਹੈ?",
    "ਟਾਇਰ ਪੰਕਚਰ ਹੋ ਗਿਆ", "ਗੱਡੀ ਖਰਾਬ ਹੋ ਗਈ", "ਮੈਂ ਗੇਟ ਤੇ ਹਾਂ", "ਕੀ ਮੇਰਾ ਸਲਾਟ ਹਾਲੇ ਵੀ ਚਾਲੂ ਹੈ?",
    "ਅਨਲੋਡਿੰਗ ਕਿੰਨੇ ਵਜੇ ਹੋਵੇਗੀ?", "ਮੀਂਹ ਕਰਕੇ ਦੇਰ ਹੋਵੇਗੀ", "ਮੈਨੂੰ {t} ਤੋਂ ਪਹਿਲਾਂ ਨਿਕਲਣਾ ਹੈ", "ਇੱਕ ਘੰਟਾ ਲੇਟ ਹਾਂ",
    "ਬੁਕਿੰਗ ਪੱਕੀ ਕਰ ਦਿਓ", "ਕਿਹੜੇ ਡੌਕ ਤੇ ਜਾਣਾ ਹੈ?", "ਕੋਈ ਮੈਨੂੰ ਕਾਲ ਕਰ ਸਕਦਾ ਹੈ?", "ਮੈਂ ਸਮੇਂ ਤੇ ਹਾਂ",
    "ਯਾਰਡ ਵਿੱਚ ਪਹੁੰਚ ਗਿਆ ਹਾਂ", "ਸ਼ਾਮ ਨੂੰ ਕੋਈ ਸਲਾਟ ਮਿਲੇਗਾ?", "ਠੀਕ ਹੈ, ਪੱਕਾ", "ਰਸਤਾ ਬੰਦ ਹੈ",
]


def _fill(tpl: str, rng: random.Random) -> str:
    h = rng.randint(6, 21)
    return tpl.format(t=f"{h}:{rng.choice(['00', '15', '20', '30', '45'])}", n=rng.choice([15, 20, 30, 45, 60, 90]),
                      h=rng.choice([h, f"{h % 12 or 12} pm", f"{h}"]))


def _noise(s: str, rng: random.Random) -> str:
    r = rng.random()
    if r < 0.2:
        s = s.lower()
    elif r < 0.3:
        s = s.upper()
    if rng.random() < 0.2 and len(s) > 8:
        i = rng.randrange(1, len(s) - 1)
        s = s[:i] + s[i + 1:]  # dropped character typo
    if rng.random() < 0.15:
        s = s.rstrip("?.!") + rng.choice(["", " pls", " bhai", " sir", " ji"])
    return s


def corpus(seed: int = 42, per_template: int = 8, groups: bool = False):
    """Returns (X, y) or, with groups=True, (X, y, template_ids) for a held-out-template evaluation."""
    rng = random.Random(seed)
    X, y, g = [], [], []
    for label, tpls in (("en", EN), ("hi-Latn", HI_LATN), ("hi", HI), ("pa", PA)):
        for ti, tpl in enumerate(tpls):
            for _ in range(per_template):
                X.append(_noise(_fill(tpl, rng), rng))
                y.append(label)
                g.append(f"{label}:{ti}")
    return (X, y, g) if groups else (X, y)
