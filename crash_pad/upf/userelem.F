*deck,UserElem    USERDISTRIB                                 jxw
      subroutine UserElem (elId, matId, keyMtx, lumpm, nDim, nNodes,
     &                     Nodes, nIntPnts, nUsrDof, kEStress,
     &                     keyAnsMat, keySym, nKeyOpt, KeyOpt,
     &                     temper, temperB, tRef, kTherm,
     &                     nPress, Press, kPress, nReal, RealConst,
     &                     nSaveVars, saveVars, xRef, xCur,
     &                     TotValDofs, IncValDofs, ItrValDofs,
     &                     VelValDofs, AccValDofs,
     &                     kfstps, nlgeom, nrkey, outkey, elPrint, iott,
     &                     keyHisUpd, ldstep, isubst, ieqitr, timval,
     &                     keyEleErr, keyEleCnv,
     &                     eStiff, eMass, eDamp, eSStiff,
     &                     fExt, fInt, elVol, elMass, elCG,
     &                     nRsltBsc, RsltBsc, nRsltVar, RsltVar,
     &                     nElEng, elEnergy)
c***********************************************************************
c     ANSYS MAPDL USER300 Element: 3D Expansion-Type Tube Crash Pad
c       - 2-node, 3D (6-DOF: UX, UY, UZ) two-force strut element
c         (pin-ended spherical joints at both ends -> zero pad bending)
c       - Exact thin-walled conical slab equilibrium ODE (hoop + fric)
c         + meridional entry/exit bending + Ludwik work hardening
c         + Cowper-Symonds dynamic strain-rate amplification
c       - Irreversible plastic return-mapping + hard-stop bottoming-out
c       - Exact NLGEOM=1 3D finite-rotation geometric stiffness & tilt
c
c     APDL Setup (default units: mm-tonne-s-N-MPa):
c       USRELEM, 2, 3, LINE, 14, 8, 8, 0, 1, 0, 0
c       USRDOF, DEFINE, UX, UY, UZ
c       ET, matid, USER300
c       KEYOPT, matid, 1, 0     ! 0=Compression-only, 1=Bidirectional
c       KEYOPT, matid, 2, 0     ! 0=Tresca, 1=von Mises (2/sqrt(3))
c
c     RealConst(1..14) layout (1:1 match with upf/upf_config.py):
c       (1)  D_i0      : Initial tube inner diameter [mm]
c       (2)  t_0       : Initial tube wall thickness [mm]
c       (3)  D_m       : Expanded mandrel outer diameter [mm]
c       (4)  alpha_deg : Mandrel semi-cone taper angle [deg]
c       (5)  L_stroke  : Usable expansion stroke limit [mm]
c       (6)  L_tube    : Total unexpanded tube length [mm]
c       (7)  mu        : Coulomb friction coefficient [-]
c       (8)  E_mod     : Young's modulus [MPa]
c       (9)  sigma_y   : Initial yield strength [MPa]
c       (10) K_hard    : Ludwik hardening coefficient [MPa] (>= 0)
c       (11) n_hard    : Ludwik hardening exponent [-] (> 0)
c       (12) cs_D      : Cowper-Symonds D [s^-1] (<= 0 disables)
c       (13) cs_q      : Cowper-Symonds q [-]
c       (14) n_par     : Parallel tubes multiplier (>= 1)
c
c     saveVars(1..8) layout:
c       (1) s_pl_pos  : Committed compressive plastic stroke [mm]
c       (2) s_pl_neg  : Committed tensile plastic stroke [mm]
c       (3) s_prev    : Previous converged axial compression [mm]
c       (4) f_prev    : Previous converged signed axial force [N]
c       (5) tilt_max  : Peak spherical-joint tilt angle [deg]
c       (6) tot_work  : Cumulative internal work [N*mm]
c       (7) bot_flag  : Bottoming-out indicator (0 or 1)
c       (8) init_flg  : Initialization flag (1.0 once initialized)
c***********************************************************************
#include "impcom.inc"
c
      integer, intent(in) :: elId, matId, keyMtx(10), lumpm, nDim,
     &                       nNodes, Nodes(nNodes), nIntPnts, nUsrDof,
     &                       kEStress, keyAnsMat, keySym, nKeyOpt,
     &                       KeyOpt(nKeyOpt), kTherm, nPress, kPress,
     &                       nReal, nSaveVars, kfstps, nlgeom, nrkey,
     &                       outkey, elPrint, iott, keyHisUpd, ldstep,
     &                       isubst, ieqitr, nRsltBsc, nRsltVar, nElEng
      integer, intent(inout) :: keyEleErr, keyEleCnv
c
      double precision, intent(in) :: temper(nNodes), temperB(nNodes),
     &                       tRef, Press(nPress), RealConst(nReal),
     &                       xRef(nDim, nNodes), xCur(nDim, nNodes),
     &                       TotValDofs(nUsrDof), IncValDofs(nUsrDof),
     &                       ItrValDofs(nUsrDof), VelValDofs(nUsrDof),
     &                       AccValDofs(nUsrDof), timval
      double precision, intent(inout) :: saveVars(nSaveVars)
      double precision, intent(out) ::
     &                       eStiff(nUsrDof, nUsrDof),
     &                       eMass(nUsrDof, nUsrDof),
     &                       eDamp(nUsrDof, nUsrDof),
     &                       eSStiff(nUsrDof, nUsrDof),
     &                       fExt(nUsrDof), fInt(nUsrDof),
     &                       elVol, elMass, elCG(3),
     &                       RsltBsc(nRsltBsc), RsltVar(nRsltVar),
     &                       elEnergy(nElEng)
c
c     --- Local constants and variables ---
      double precision, parameter :: PI = 3.14159265358979323846d0
      double precision, parameter :: ZERO = 0.0d0
      double precision, parameter :: ONE  = 1.0d0
      double precision, parameter :: HALF = 0.5d0
      double precision, parameter :: TWO  = 2.0d0
      double precision, parameter :: POST_RATIO = 1.0d-6
c
      integer :: i, j, kOpt1, kOpt2
      double precision :: dI0, t0, dM, alphaD, lStrk, lTube, mu
      double precision :: eMod, sigY, kHard, nHard, csD, csQ, nPar
      double precision :: rI0, rM, r0, r1, alpha, tanA, lCone, lamY
      double precision :: a0Tot, kE, kP, fSS, dfDum, dR, rateFc
      double precision :: l0Vec(3), l0, e0(3), du(3), dv(3)
      double precision :: lVec(3), lCur, eCur(3), s, sDot
      double precision :: cosTh, tiltDg, sPlPos, sPlNeg
      double precision :: fAx, kT, cT, spNew, snNew, botFlg
      double precision :: fp, kp, cp, botP, fn, kn, cn, botN
      double precision :: k3(3, 3), c3(3, 3), ee, geoFac
      double precision :: sPrev, fPrev, dWork, totWrk, tltMax, botMax
c
      external exp_force_radius, exp_eval_unilateral
c
c     --- Basic sanity checks ---
      keyEleErr = 0
      keyEleCnv = 1
      if (nNodes .ne. 2 .or. nDim .ne. 3 .or. nUsrDof .ne. 6) then
         keyEleErr = 1
         return
      endif
      if (nReal .lt. 14 .or. nSaveVars .lt. 8) then
         keyEleErr = 1
         return
      endif
c
c     --- Zero optional outputs ---
      if (keyMtx(1) .eq. 1) eStiff  = ZERO
      if (keyMtx(2) .eq. 1) eMass   = ZERO
      if (keyMtx(3) .eq. 1) eDamp   = ZERO
      if (keyMtx(4) .eq. 1) eSStiff = ZERO
      if (keyMtx(5) .eq. 1) fExt    = ZERO
      if (keyMtx(6) .eq. 1) fInt    = ZERO
      RsltBsc  = ZERO
      RsltVar  = ZERO
      elEnergy = ZERO
      elVol    = ZERO
      elMass   = ZERO
      do i = 1, 3
         elCG(i) = HALF * (xRef(i, 1) + xRef(i, 2))
      enddo
c
c     --- Initialize saved state on first call ---
      if (saveVars(8) .lt. HALF) then
         do i = 1, nSaveVars
            saveVars(i) = ZERO
         enddo
         if (keyHisUpd .eq. 1) saveVars(8) = ONE
      endif
c
c     --- Unpack and validate RealConst(1..14) ---
      dI0    = RealConst(1)
      t0     = RealConst(2)
      dM     = RealConst(3)
      alphaD = RealConst(4)
      lStrk  = RealConst(5)
      lTube  = RealConst(6)
      mu     = RealConst(7)
      eMod   = RealConst(8)
      sigY   = RealConst(9)
      kHard  = RealConst(10)
      nHard  = RealConst(11)
      csD    = RealConst(12)
      csQ    = RealConst(13)
      nPar   = RealConst(14)
c
      if (dI0 .le. ZERO .or. t0 .le. ZERO .or. dM .le. dI0
     &    .or. alphaD .lt. ONE .or. alphaD .gt. 75.0d0
     &    .or. lStrk .le. ZERO .or. lTube .lt. lStrk
     &    .or. mu .lt. ZERO .or. eMod .le. ZERO .or. sigY .le. ZERO
     &    .or. kHard .lt. ZERO .or. nHard .le. ZERO
     &    .or. nPar .lt. ONE) then
         keyEleErr = 1
         return
      endif
      if (csD .gt. ZERO .and. csQ .le. ZERO) then
         keyEleErr = 1
         return
      endif
c
      kOpt1 = 0
      kOpt2 = 0
      if (nKeyOpt .ge. 1) kOpt1 = KeyOpt(1)
      if (nKeyOpt .ge. 2) kOpt2 = KeyOpt(2)
      if (kOpt2 .eq. 0) then
         lamY = ONE
      else
         lamY = TWO / dsqrt(3.0d0)
      endif
c
c     --- Derived expansion-tube geometry & stiffness ---
      rI0   = HALF * dI0
      rM    = HALF * dM
      r0    = rI0 + HALF * t0
      r1    = rM  + HALF * t0
      alpha = alphaD * PI / 180.0d0
      tanA  = dtan(alpha)
      lCone = (rM - rI0) / tanA
      a0Tot = nPar * PI * ((rI0 + t0)**2 - rI0**2)
      kE    = eMod * a0Tot / lTube
      kP    = POST_RATIO * kE
c
      call exp_force_radius(rI0, t0, rM, alpha, mu, sigY,
     &                      kHard, nHard, nPar, lamY, fSS, dfDum)
c
      dR = r1 - r0
      if (dR .gt. 1.0d-12) then
         rateFc = tanA * dlog(r1 / r0) / dR
      else
         rateFc = tanA / r0
      endif
c
c     --- 3D Pin-to-Pin Kinematics (NLGEOM=1 exact spherical swing) ---
      do i = 1, 3
         l0Vec(i) = xRef(i, 2) - xRef(i, 1)
         du(i)    = TotValDofs(3 + i) - TotValDofs(i)
         dv(i)    = VelValDofs(3 + i) - VelValDofs(i)
      enddo
      l0 = dsqrt(l0Vec(1)**2 + l0Vec(2)**2 + l0Vec(3)**2)
      if (l0 .lt. 1.0d-12) then
         keyEleErr = 1
         return
      endif
      do i = 1, 3
         e0(i) = l0Vec(i) / l0
      enddo
c
      if (nlgeom .eq. 1) then
         do i = 1, 3
            lVec(i) = l0Vec(i) + du(i)
         enddo
         lCur = dsqrt(lVec(1)**2 + lVec(2)**2 + lVec(3)**2)
         if (lCur .lt. 1.0d-12) then
            keyEleErr = 1
            return
         endif
         do i = 1, 3
            eCur(i) = lVec(i) / lCur
         enddo
         s    = l0 - lCur
         sDot = -(eCur(1)*dv(1) + eCur(2)*dv(2) + eCur(3)*dv(3))
         cosTh = eCur(1)*e0(1) + eCur(2)*e0(2) + eCur(3)*e0(3)
         if (cosTh .gt. ONE)  cosTh = ONE
         if (cosTh .lt. -ONE) cosTh = -ONE
         tiltDg = dacos(cosTh) * 180.0d0 / PI
      else
         lCur = l0
         do i = 1, 3
            eCur(i) = e0(i)
         enddo
         s      = -(e0(1)*du(1) + e0(2)*du(2) + e0(3)*du(3))
         sDot   = -(e0(1)*dv(1) + e0(2)*dv(2) + e0(3)*dv(3))
         tiltDg = ZERO
      endif
c
c     --- Elastoplastic Return-Mapping Evaluation ---
      sPlPos = saveVars(1)
      sPlNeg = saveVars(2)
c
      if (kOpt1 .eq. 0) then
         call exp_eval_unilateral(s, sDot, sPlPos, 1,
     &                            rI0, t0, rM, alpha, tanA, lCone,
     &                            lStrk, mu, sigY, kHard, nHard, nPar,
     &                            lamY, kE, kP, fSS, csD, csQ, rateFc,
     &                            fAx, kT, cT, spNew, botFlg)
         snNew = sPlNeg
      else
         call exp_eval_unilateral(s, sDot, sPlPos, 1,
     &                            rI0, t0, rM, alpha, tanA, lCone,
     &                            lStrk, mu, sigY, kHard, nHard, nPar,
     &                            lamY, kE, kP, fSS, csD, csQ, rateFc,
     &                            fp, kp, cp, spNew, botP)
         call exp_eval_unilateral(-s, -sDot, sPlNeg, 0,
     &                            rI0, t0, rM, alpha, tanA, lCone,
     &                            lStrk, mu, sigY, kHard, nHard, nPar,
     &                            lamY, kE, kP, fSS, csD, csQ, rateFc,
     &                            fn, kn, cn, snNew, botN)
         fAx    = fp - fn
         kT     = kp + kn
         cT     = cp + cn
         botFlg = dmax1(botP, botN)
      endif
c
c     --- Assemble 6-DOF Internal Force, Tangent Stiffness & Damping ---
      if (keyMtx(6) .eq. 1) then
         do i = 1, 3
            fInt(i)     =  fAx * eCur(i)
            fInt(3 + i) = -fAx * eCur(i)
         enddo
      endif
c
      if (keyMtx(1) .eq. 1) then
         if (nlgeom .eq. 1) then
            geoFac = fAx / lCur
         else
            geoFac = ZERO
         endif
         do i = 1, 3
            do j = 1, 3
               ee = eCur(i) * eCur(j)
               if (i .eq. j) then
                  k3(i, j) = kT * ee - geoFac * (ONE - ee)
               else
                  k3(i, j) = (kT + geoFac) * ee
               endif
               eStiff(i,     j)     =  k3(i, j)
               eStiff(i,     3 + j) = -k3(i, j)
               eStiff(3 + i, j)     = -k3(i, j)
               eStiff(3 + i, 3 + j) =  k3(i, j)
            enddo
         enddo
      endif
c
      if (keyMtx(3) .eq. 1) then
         do i = 1, 3
            do j = 1, 3
               c3(i, j) = cT * eCur(i) * eCur(j)
               eDamp(i,     j)     =  c3(i, j)
               eDamp(i,     3 + j) = -c3(i, j)
               eDamp(3 + i, j)     = -c3(i, j)
               eDamp(3 + i, 3 + j) =  c3(i, j)
            enddo
         enddo
      endif
c
      if (keyMtx(4) .eq. 1) then
         geoFac = fAx / lCur
         do i = 1, 3
            do j = 1, 3
               ee = eCur(i) * eCur(j)
               if (i .eq. j) then
                  k3(i, j) = -geoFac * (ONE - ee)
               else
                  k3(i, j) =  geoFac * ee
               endif
               eSStiff(i,     j)     =  k3(i, j)
               eSStiff(i,     3 + j) = -k3(i, j)
               eSStiff(3 + i, j)     = -k3(i, j)
               eSStiff(3 + i, 3 + j) =  k3(i, j)
            enddo
         enddo
      endif
c
c     --- Post-processing Results & Work ---
      sPrev  = saveVars(3)
      fPrev  = saveVars(4)
      dWork  = HALF * (fPrev + fAx) * (s - sPrev)
      totWrk = saveVars(6) + dWork
      tltMax = dmax1(saveVars(5), tiltDg)
      botMax = dmax1(saveVars(7), botFlg)
c
      if (nRsltVar .ge. 8) then
         RsltVar(1) = s
         RsltVar(2) = spNew
         RsltVar(3) = fAx
         RsltVar(4) = kT
         RsltVar(5) = tiltDg
         RsltVar(6) = tltMax
         RsltVar(7) = botMax
         RsltVar(8) = totWrk
      endif
      if (nElEng .ge. 1) then
         elEnergy(1) = totWrk
      endif
c
c     --- Commit history ONLY on converged substep ---
      if (keyHisUpd .eq. 1) then
         saveVars(1) = spNew
         saveVars(2) = snNew
         saveVars(3) = s
         saveVars(4) = fAx
         saveVars(5) = tltMax
         saveVars(6) = totWrk
         saveVars(7) = botMax
         saveVars(8) = ONE
      endif
c
      return
      end
c
c***********************************************************************
      subroutine exp_slab_factor(B, eps, phi, dphi)
c     Numerically stable ((1+B)/B)*(1 - exp(-B*eps)) and d(phi)/d(eps)
c***********************************************************************
      implicit none
      double precision, intent(in)  :: B, eps
      double precision, intent(out) :: phi, dphi
      double precision :: x, expMx
c
      if (eps .le. 0.0d0) then
         phi  = 0.0d0
         dphi = 1.0d0 + B
         return
      endif
      x = B * eps
      if (dabs(B) .lt. 1.0d-4 .or. dabs(x) .lt. 1.0d-4) then
         phi  = (1.0d0 + B) * eps
     &        * (1.0d0 - 0.5d0*x + (x*x)/6.0d0 - (x*x*x)/24.0d0
     &           + (x*x*x*x)/120.0d0)
         dphi = (1.0d0 + B)
     &        * (1.0d0 - x + 0.5d0*x*x - (x*x*x)/6.0d0
     &           + (x*x*x*x)/24.0d0)
      else
         expMx = dexp(-x)
         phi   = (1.0d0 + B) * (1.0d0 - expMx) / B
         dphi  = (1.0d0 + B) * expMx
      endif
      return
      end
c
c***********************************************************************
      subroutine exp_force_radius(rI0, t0, rAct, alpha, mu, sigY,
     &                            kHard, nHard, nPar, lamY,
     &                            fQs, dfDr)
c     Quasi-static expansion force & exact derivative dF_qs/dr_act
c***********************************************************************
      implicit none
      double precision, parameter :: PI = 3.14159265358979323846d0
      double precision, intent(in)  :: rI0, t0, rAct, alpha, mu, sigY
      double precision, intent(in)  :: kHard, nHard, nPar, lamY
      double precision, intent(out) :: fQs, dfDr
      double precision :: r0, r1, a0, eps, depsDr, s0, ds0Dr
      double precision :: B, phi, dphiDe, dphiDr, fHf, dfHfDr
      double precision :: rM, lb, dlbDr, dR, sh, h, psi, dhDr, dpsiDr
      double precision :: gVal, dgDr, coeffB, fBnd, dfBndDr
      external exp_slab_factor
c
      if (rAct .le. rI0) then
         fQs  = 0.0d0
         dfDr = 0.0d0
         return
      endif
c
      r0     = rI0 + 0.5d0 * t0
      r1     = rAct + 0.5d0 * t0
      a0     = nPar * PI * ((rI0 + t0)**2 - rI0**2)
      eps    = dlog(r1 / r0)
      depsDr = 1.0d0 / r1
c
      if (kHard .gt. 0.0d0 .and. eps .gt. 0.0d0) then
         s0    = sigY + (kHard / (nHard + 1.0d0)) * (eps**nHard)
         ds0Dr = (kHard * nHard / (nHard + 1.0d0))
     &         * (eps**(nHard - 1.0d0)) * depsDr
      else
         s0    = sigY
         ds0Dr = 0.0d0
      endif
c
      B = mu / dtan(alpha)
      call exp_slab_factor(B, eps, phi, dphiDe)
      dphiDr = dphiDe * depsDr
      fHf    = lamY * a0 * s0 * phi
      dfHfDr = lamY * a0 * (ds0Dr * phi + s0 * dphiDr)
c
      rM     = 0.5d0 * (r0 + r1)
      lb     = dsqrt(rM * t0)
      dlbDr  = 0.25d0 * t0 / lb
      dR     = r1 - r0
      sh     = dsin(0.5d0 * alpha)
      h      = dsqrt(dR*dR + (lb*sh)*(lb*sh))
      psi    = (dR / h) * sh
      dhDr   = (dR + (lb*sh)*(dlbDr*sh)) / h
      dpsiDr = sh * (h - dR * dhDr) / (h * h)
c
      gVal    = 2.0d0 * dsqrt(rM)
      dgDr    = 0.5d0 / dsqrt(rM)
      coeffB  = nPar * PI * lamY * (t0**1.5d0)
      fBnd    = coeffB * s0 * gVal * psi
      dfBndDr = coeffB * (ds0Dr*gVal*psi + s0*dgDr*psi + s0*gVal*dpsiDr)
c
      fQs  = fHf + fBnd
      dfDr = dfHfDr + dfBndDr
      return
      end
c
c***********************************************************************
      subroutine exp_eval_unilateral(s, sDot, sPl, useIni,
     &                               rI0, t0, rM, alpha, tanA, lCone,
     &                               lStrk, mu, sigY, kHard, nHard,
     &                               nPar, lamY, kE, kP, fSS, csD, csQ,
     &                               rateFc, fOut, kT, cT, sPlNew,
     &                               botFlg)
c     Unilateral compression-only elastoplastic return-mapping + rate
c***********************************************************************
      implicit none
      double precision, parameter :: VEL_EPS = 1.0d-9
      integer, intent(in) :: useIni
      double precision, intent(in) :: s, sDot, sPl, rI0, t0, rM, alpha
      double precision, intent(in) :: tanA, lCone, lStrk, mu, sigY
      double precision, intent(in) :: kHard, nHard, nPar, lamY
      double precision, intent(in) :: kE, kP, fSS, csD, csQ, rateFc
      double precision, intent(out) :: fOut, kT, cT, sPlNew, botFlg
      double precision :: fTrl, vPos, ed, invQ, term, daf, ddafDv
      double precision :: rAct, fBas, dfDr, dfBasDs, fEnv, dfDs, dfDv
      double precision :: fLimQs, sPlCap, fEl
      external exp_force_radius
c
      if (s .le. sPl) then
         fOut   = 0.0d0
         if (useIni .eq. 1 .and. sPl .eq. 0.0d0
     &       .and. dabs(s) .le. 1.0d-12) then
            kT  = kE
         else
            kT  = 0.0d0
         endif
         cT     = 0.0d0
         sPlNew = sPl
         botFlg = 0.0d0
         return
      endif
c
      vPos = dmax1(sDot, 0.0d0)
      if (csD .gt. 0.0d0 .and. vPos .gt. VEL_EPS) then
         ed     = vPos * rateFc
         invQ   = 1.0d0 / csQ
         term   = (ed / csD)**invQ
         daf    = 1.0d0 + term
         ddafDv = invQ * term / vPos
      else
         daf    = 1.0d0
         ddafDv = 0.0d0
      endif
c
      fTrl = kE * (s - sPl)
      if (s .le. lStrk) then
         if (s .lt. lCone) then
            rAct = rI0 + s * tanA
            call exp_force_radius(rI0, t0, rAct, alpha, mu, sigY,
     &                            kHard, nHard, nPar, lamY, fBas, dfDr)
            dfBasDs = dfDr * tanA
         else
            fBas    = fSS + kP * (s - lCone)
            dfBasDs = kP
         endif
         fEnv = fBas * daf
         dfDs = dfBasDs * daf
         dfDv = fBas * ddafDv
         if (fTrl .le. fEnv) then
            fOut   = fTrl
            kT     = kE
            cT     = 0.0d0
            sPlNew = sPl
            botFlg = 0.0d0
         else
            fOut   = fEnv
            kT     = dfDs
            if (sDot .gt. VEL_EPS) then
               cT = dfDv
            else
               cT = 0.0d0
            endif
            sPlNew = dmax1(sPl, s - fEnv / kE)
            botFlg = 0.0d0
         endif
         return
      endif
c
c     --- Bottoming-out hard contact stop (s > lStrk) ---
      if (lStrk .lt. lCone) then
         rAct = rI0 + lStrk * tanA
         call exp_force_radius(rI0, t0, rAct, alpha, mu, sigY,
     &                         kHard, nHard, nPar, lamY, fLimQs, dfDr)
      else
         fLimQs = fSS + kP * (lStrk - lCone)
      endif
      sPlCap = dmax1(0.0d0, lStrk - fLimQs / kE)
      sPlNew = dmax1(sPl, sPlCap)
      fEl    = fLimQs + kE * (s - lStrk)
      botFlg = 1.0d0
c
      if (sDot .lt. 0.0d0) then
         fOut = dmax1(0.0d0, fEl)
         kT   = kE
         cT   = 0.0d0
         return
      endif
c
      if (s .lt. lCone) then
         rAct = rI0 + s * tanA
         call exp_force_radius(rI0, t0, rAct, alpha, mu, sigY,
     &                         kHard, nHard, nPar, lamY, fBas, dfDr)
         dfBasDs = dfDr * tanA
      else
         fBas    = fSS + kP * (s - lCone)
         dfBasDs = kP
      endif
      fEnv = fBas * daf + kE * (s - lStrk)
      dfDs = dfBasDs * daf + kE
      dfDv = fBas * ddafDv
      if (fEnv .ge. fEl) then
         fOut = fEnv
         kT   = dfDs
         if (sDot .gt. VEL_EPS) then
            cT = dfDv
         else
            cT = 0.0d0
         endif
      else
         fOut = fEl
         kT   = kE
         cT   = 0.0d0
      endif
      return
      end
