// Emacs style mode select   -*- C++ -*- 
//-----------------------------------------------------------------------------
//
// $Id:$
//
// Copyright (C) 1993-1996 by id Software, Inc.
//
// This source is available for distribution and/or modification
// only under the terms of the DOOM Source Code License as
// published by id Software. All rights reserved.
//
// The source is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// FITNESS FOR A PARTICULAR PURPOSE. See the DOOM Source Code License
// for more details.
//
// $Log:$
//
// DESCRIPTION:
//	Fixed point implementation.
//
//-----------------------------------------------------------------------------


static const char
rcsid[] = "$Id: m_bbox.c,v 1.1 1997/02/03 22:45:10 b1 Exp $";

#include "stdlib.h"

#include "doomtype.h"
#include "i_system.h"

#ifdef __GNUG__
#pragma implementation "m_fixed.h"
#endif
#include "m_fixed.h"




// Fixme. __USE_C_FIXED__ or something.

fixed_t
FixedMul
( fixed_t	a,
  fixed_t	b )
{
#ifdef CLIFE
    return fixmul(a, b);
#else
    return ((long long) a * (long long) b) >> FRACBITS;
#endif
}



//
// FixedDiv, C version.
//

fixed_t
FixedDiv
( fixed_t	a,
  fixed_t	b )
{
    if ( (abs(a)>>14) >= abs(b))
	return (a^b)<0 ? MININT : MAXINT;
    return FixedDiv2 (a,b);
}



#ifdef CLIFE
fixed_t FixedDiv2(fixed_t a, fixed_t b) { return fixdiv(a, b); }
#else
/* the exact quotient, one bit after the other (id's version used floating point) */
fixed_t
FixedDiv2
( fixed_t	a,
  fixed_t	b )
{
    unsigned x = a<0 ? -(unsigned)a : a, y = b<0 ? -(unsigned)b : b, r = 0, q = 0; int i;
    for (i=0 ; i<48 ; i++)
    {
	r = r<<1 | x>>31; x <<= 1; q <<= 1;
	if (r >= y) { r -= y; q |= 1; }
    }
    return (a^b)<0 ? -q : q;
}
#endif
