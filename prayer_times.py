"""Offline solar estimates, not an official mosque/Ministry timetable.

Solar declination/equation of time: NOAA solar equations.
https://gml.noaa.gov/grad/solcalc/solareqns.PDF
Fajr/Isha: configurable here as 18 degree twilight; Asr: shadow factor 1.
"""
from datetime import datetime,time,timedelta
from math import sin,cos,tan,acos,atan,pi,degrees,radians
from zoneinfo import ZoneInfo
import calendar
import re

CITIES={'seeb':('السيب',23.67,58.19),'muscat':('مسقط',23.59,58.41)}
NAMES={'fajr':'الفجر','dhuhr':'الظهر','asr':'العصر','maghrib':'المغرب','isha':'العشاء'}


def minute(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{2}:\d{2}',value):raise ValueError('استخدم الوقت HH:MM')
    h,m=map(int,value.split(':'))
    if h>23 or m>59:raise ValueError('وقت غير صالح')
    return h*60+m


def stamp(day,value,zone='Asia/Muscat'):
    return datetime.combine(day,time(),ZoneInfo(zone))+timedelta(minutes=value)


def prayers(day,city='seeb',overrides=None,zone='Asia/Muscat',duration=25,friday_duration=60):
    if city not in CITIES:raise ValueError('اختر السيب أو مسقط لأوقات الصلاة')
    label,latitude,longitude=CITIES[city]
    g=2*pi/(366 if calendar.isleap(day.year) else 365)*(day.timetuple().tm_yday-1)
    eq=229.18*(.000075+.001868*cos(g)-.032077*sin(g)-.014615*cos(2*g)-.040849*sin(2*g))
    dec=.006918-.399912*cos(g)+.070257*sin(g)-.006758*cos(2*g)+.000907*sin(2*g)-.002697*cos(3*g)+.00148*sin(3*g)
    lat=radians(latitude)
    offset=stamp(day,720,zone).utcoffset().total_seconds()/3600
    noon=720-4*longitude-eq+60*offset
    def hour_angle(altitude):
        x=(sin(radians(altitude))-sin(lat)*sin(dec))/(cos(lat)*cos(dec))
        if not -1<=x<=1:raise ValueError('تعذّر حساب الصلاة لهذا الموقع والتاريخ')
        return 4*degrees(acos(x))
    asr_alt=degrees(atan(1/(1+tan(abs(lat-dec)))))
    values={'fajr':noon-hour_angle(-18),'dhuhr':noon,'asr':noon+hour_angle(asr_alt),
            'maghrib':noon+hour_angle(-.833),'isha':noon+hour_angle(-18)}
    overrides=overrides or {}
    result=[]
    for key,name in NAMES.items():
        value=minute(overrides[key]) if overrides.get(key) else round(values[key])
        at=stamp(day,value,zone)
        length=max(duration,friday_duration) if key=='dhuhr' and day.weekday()==4 else duration
        label_name='الظهر / الجمعة' if key=='dhuhr' and day.weekday()==4 else name
        result.append(dict(key=key,name=label_name,time=at.strftime('%H:%M'),start=at.isoformat(),
                           end=(at+timedelta(minutes=length)).isoformat(),manual=bool(overrides.get(key))))
    if any(a['start']>=b['start'] for a,b in zip(result,result[1:])):raise ValueError('أوقات الصلاة يجب أن تتبع ترتيب الفجر إلى العشاء')
    return dict(city=city,city_name=label,method='حساب محلي تقديري 18°/18° · عدّل حسب مسجدك',items=result)
