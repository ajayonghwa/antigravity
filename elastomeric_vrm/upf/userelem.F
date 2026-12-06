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
c     ANSYS MAPDL USER300 Element: 3D Elastomeric Isolator
c       - Horizontal 2D Biaxial Shear:
c           Vaiana, Losanno & Ravichandran (2021) MSEM
c           (N radial closed-form 1D VRM springs, exact 2x2 Kt)
c       - Vertical 1D Asymmetric Tension/Compression:
c           Vaiana, Sessa & Rosati (2021) / Vaiana & Rosati (2023) A-VRM
c           (Distinct tension/compression stiffness, hardening & loops)
c
c     APDL Setup:
c       USRELEM, 2, 3, LINE, 20, 36, 10, 0, 1, 0, 0
c       USRDOF, DEFINE, UX, UY, UZ
c       ET, _sid, USER300
c       KEYOPT, _sid, 1, 0      ! 0=Global X/Y shear+Z vert, 1=Elem axis
c
c     RealConst(1..20) layout (1:1 match with Python config.py;
c     legacy nReal=18 also supported with eta_t=eta_c=0.0d0):
c       (1)  n_springs  : Number of radial shear springs (4..16, def 12)
c       (2)  kh_b       : Horiz. macroscopic post-yield stiffness
c       (3)  fh_0       : Horiz. macroscopic hysteretic force half-width
c       (4)  alpha_h    : Horiz. exponential transition parameter
c       (5)  beta1_h    : Horiz. isotropic radial S-hardening amp (>= 0)
c       (6)  beta2_h    : Horiz. isotropic radial S-hardening rate (>=0)
c       (7)  kv_bt      : Vert. tension asymptotic stiffness (u_z > 0)
c       (8)  kv_bc      : Vert. compression asymptotic stiffness (u_z<0)
c       (9)  gamma_s    : Vert. tension/comp transition sharpness (> 0)
c       (10) u_s        : Vert. tension/comp transition center offset
c       (11) fv_0t      : Vert. tension base hysteretic half-width (> 0)
c       (12) fv_0c      : Vert. comp base hysteretic half-width (> 0)
c       (13) alpha_vp   : Vert. loading (du_z > 0) transition rate (> 0)
c       (14) alpha_vm   : Vert. unloading (du_z < 0) transition rate(>0)
c       (15) beta1_vt   : Vert. tension hardening amplitude (>= 0)
c       (16) beta2_vt   : Vert. tension hardening rate (>= 0)
c       (17) beta1_vc   : Vert. compression hardening amplitude (>= 0)
c       (18) beta2_vc   : Vert. compression hardening rate (>= 0)
c       (19) eta_t      : Vert. tension leaf-loop slope (0<=eta_t<kv_bt)
c       (20) eta_c      : Vert. comp leaf-loop slope (0<=eta_c<kv_bc)
c
c     saveVars(1..36) layout:
c       (1..32) : (u_prev_m, f_prev_m) for radial springs m = 1..16
c       (33,34) : (uz_prev, fz_prev) for vertical Z axis
c       (35)    : cumulative internal work / energy
c       (36)    : initialization flag (1.0d0 once initialized)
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
      integer, parameter :: MAX_SPR = 16
      double precision, parameter :: PI = 3.14159265358979323846d0
      double precision, parameter :: ZERO = 0.0d0
      double precision, parameter :: ONE  = 1.0d0
      double precision, parameter :: HALF = 0.5d0
      double precision, parameter :: TWO  = 2.0d0
c
      integer :: i, j, m, nSpr, idxU, idxF, kOpt1
      double precision :: kh_b, fh_0, alpha_h, beta1_h, beta2_h
      double precision :: kb_s, f0_s, alpha_s, minKt
      double precision :: kv_bt, kv_bc, gamma_s, u_s, fv_0t, fv_0c
      double precision :: alpha_vp, alpha_vm
      double precision :: b1_vt, b2_vt, b1_vc, b2_vc, eta_t, eta_c
      double precision :: Tmat(3, 3), dvec(3), dlen, refv(3), dotp
      double precision :: ex(3), ey(3), ez(3)
      double precision :: uRelG(3), uLoc(3), ux, uy, uz
      double precision :: theta, cm, sm, um, umPrev, fmPrev, fm, ktm
      double precision :: rad, fH, dfH, nx, ny, secH, diffH, k0H
      double precision :: fx, fy, fz, kxx, kxy, kyy, kzz
      double precision :: uzPrev, fzPrev, dwork, totWork
      double precision :: fLoc(3), kLoc(3, 3), fGlob(3), kGlob(3, 3)
      double precision :: tmpM(3, 3)
      double precision :: uTrH(MAX_SPR), fTrH(MAX_SPR)
c
      external vrm_sym_step, vrm_asym_step, vrm_sinh_hard
c
c     --- Basic sanity checks ---
      keyEleErr = 0
      keyEleCnv = 1
      if (nNodes .ne. 2 .or. nDim .ne. 3 .or. nUsrDof .ne. 6) then
         keyEleErr = 1
         return
      endif
      if (nReal .lt. 18 .or. nSaveVars .lt. 36) then
         keyEleErr = 1
         return
      endif
c
c     --- Zero optional outputs ---
      if (keyMtx(1) .eq. 1) eStiff = ZERO
      if (keyMtx(2) .eq. 1) eMass  = ZERO
      if (keyMtx(3) .eq. 1) eDamp  = ZERO
      if (keyMtx(4) .eq. 1) eSStiff = ZERO
      if (keyMtx(5) .eq. 1) fExt   = ZERO
      if (keyMtx(6) .eq. 1) fInt   = ZERO
      elVol  = ZERO
      elMass = ZERO
      elCG(1) = HALF * (xRef(1, 1) + xRef(1, 2))
      elCG(2) = HALF * (xRef(2, 1) + xRef(2, 2))
      elCG(3) = HALF * (xRef(3, 1) + xRef(3, 2))
c
c     --- Initialize saved state on first call ---
      if (saveVars(36) .lt. HALF) then
         do i = 1, nSaveVars
            saveVars(i) = ZERO
         enddo
         if (keyHisUpd .eq. 1) saveVars(36) = ONE
      endif
c
c     --- Unpack and validate RealConst(1..18) ---
      nSpr     = nint(RealConst(1))
      if (nSpr .lt. 4) nSpr = 4
      if (nSpr .gt. MAX_SPR) nSpr = MAX_SPR
      kh_b     = RealConst(2)
      fh_0     = RealConst(3)
      alpha_h  = RealConst(4)
      beta1_h  = RealConst(5)
      beta2_h  = RealConst(6)
c
      kv_bt    = RealConst(7)
      kv_bc    = RealConst(8)
      gamma_s  = RealConst(9)
      u_s      = RealConst(10)
      fv_0t    = RealConst(11)
      fv_0c    = RealConst(12)
      alpha_vp = RealConst(13)
      alpha_vm = RealConst(14)
      b1_vt    = RealConst(15)
      b2_vt    = RealConst(16)
      b1_vc    = RealConst(17)
      b2_vc    = RealConst(18)
      eta_t    = ZERO
      eta_c    = ZERO
      if (nReal .ge. 20) then
         eta_t = RealConst(19)
         eta_c = RealConst(20)
      endif
c
      if (kh_b .le. ZERO .or. fh_0 .le. ZERO .or. alpha_h .le. ZERO
     &    .or. kv_bt .le. ZERO .or. kv_bc .le. ZERO
     &    .or. gamma_s .le. ZERO .or. fv_0t .le. ZERO
     &    .or. fv_0c .le. ZERO .or. alpha_vp .le. ZERO
     &    .or. alpha_vm .le. ZERO .or. eta_t .lt. ZERO
     &    .or. eta_c .lt. ZERO) then
         keyEleErr = 1
         return
      endif
      minKt = 1.0d-9 * dmax1(kh_b, kv_bc, kv_bt, ONE)
c
c     --- Build local coordinate rotation matrix Tmat(:,1..3) ---
      kOpt1 = 0
      if (nKeyOpt .ge. 1) kOpt1 = KeyOpt(1)
      if (kOpt1 .eq. 0) then
         Tmat = ZERO
         Tmat(1, 1) = ONE
         Tmat(2, 2) = ONE
         Tmat(3, 3) = ONE
      else
         do i = 1, 3
            dvec(i) = xRef(i, 2) - xRef(i, 1)
         enddo
         dlen = dsqrt(dvec(1)**2 + dvec(2)**2 + dvec(3)**2)
         if (dlen .lt. 1.0d-12) then
            keyEleErr = 1
            return
         endif
         do i = 1, 3
            ez(i) = dvec(i) / dlen
         enddo
         refv(1) = ONE
         refv(2) = ZERO
         refv(3) = ZERO
         dotp = ez(1)*refv(1) + ez(2)*refv(2) + ez(3)*refv(3)
         if (dabs(dotp) .gt. 0.9d0) then
            refv(1) = ZERO
            refv(2) = ONE
            refv(3) = ZERO
            dotp = ez(1)*refv(1) + ez(2)*refv(2) + ez(3)*refv(3)
         endif
         do i = 1, 3
            ex(i) = refv(i) - dotp * ez(i)
         enddo
         dlen = dsqrt(ex(1)**2 + ex(2)**2 + ex(3)**2)
         do i = 1, 3
            ex(i) = ex(i) / dlen
         enddo
         ey(1) = ez(2)*ex(3) - ez(3)*ex(2)
         ey(2) = ez(3)*ex(1) - ez(1)*ex(3)
         ey(3) = ez(1)*ex(2) - ez(2)*ex(1)
         do i = 1, 3
            Tmat(i, 1) = ex(i)
            Tmat(i, 2) = ey(i)
            Tmat(i, 3) = ez(i)
         enddo
      endif
c
c     --- Relative displacement in local axes: uLoc = T^T * (u2 - u1) ---
      do i = 1, 3
         uRelG(i) = TotValDofs(3 + i) - TotValDofs(i)
      enddo
      do i = 1, 3
         uLoc(i) = Tmat(1, i)*uRelG(1) + Tmat(2, i)*uRelG(2)
     &           + Tmat(3, i)*uRelG(3)
      enddo
      ux = uLoc(1)
      uy = uLoc(2)
      uz = uLoc(3)
c
c     --- 1. Horizontal 2D MSEM + exact isotropic radial hardening ---
      kb_s    = (TWO / dble(nSpr)) * kh_b
      f0_s    = (PI  / (TWO * dble(nSpr))) * fh_0
      alpha_s = alpha_h
c
      fx    = ZERO
      fy    = ZERO
      kxx   = ZERO
      kxy   = ZERO
      kyy   = ZERO
      dwork = ZERO
c
      do m = 1, nSpr
         theta = dble(m - 1) * PI / dble(nSpr)
         cm = dcos(theta)
         sm = dsin(theta)
         um = ux * cm + uy * sm
c
         idxU = 2 * m - 1
         idxF = 2 * m
         umPrev = saveVars(idxU)
         fmPrev = saveVars(idxF)
c
         call vrm_sym_step(um, umPrev, fmPrev,
     &                     kb_s, f0_s, alpha_s, ZERO, ZERO, minKt,
     &                     fm, ktm)
         uTrH(m) = um
         fTrH(m) = fm
c
         fx  = fx  + fm  * cm
         fy  = fy  + fm  * sm
         kxx = kxx + ktm * cm * cm
         kxy = kxy + ktm * cm * sm
         kyy = kyy + ktm * sm * sm
         dwork = dwork + HALF * (fmPrev + fm) * (um - umPrev)
      enddo
c
      if (beta1_h .gt. ZERO .and. beta2_h .gt. ZERO) then
         rad = dsqrt(ux * ux + uy * uy)
         if (rad .le. 1.0d-12) then
            k0H = TWO * beta1_h * beta2_h
            fx  = fx  + k0H * ux
            fy  = fy  + k0H * uy
            kxx = kxx + k0H
            kyy = kyy + k0H
         else
            call vrm_sinh_hard(rad, beta1_h, beta2_h, fH, dfH)
            nx    = ux / rad
            ny    = uy / rad
            secH  = fH / rad
            diffH = dfH - secH
            fx    = fx  + fH * nx
            fy    = fy  + fH * ny
            kxx   = kxx + secH + diffH * nx * nx
            kxy   = kxy + diffH * nx * ny
            kyy   = kyy + secH + diffH * ny * ny
         endif
      endif
c
c     --- 2. Vertical 1D Asymmetric / Leaf VRM ---
      uzPrev = saveVars(33)
      fzPrev = saveVars(34)
      call vrm_asym_step(uz, uzPrev, fzPrev,
     &                   kv_bt, kv_bc, gamma_s, u_s, fv_0t, fv_0c,
     &                   alpha_vp, alpha_vm, b1_vt, b2_vt, b1_vc, b2_vc,
     &                   eta_t, eta_c, minKt, fz, kzz)
      dwork = dwork + HALF * (fzPrev + fz) * (uz - uzPrev)
      totWork = saveVars(35) + dwork
c
c     --- 3. Transform local F_loc, K_loc to global 6-DOF fInt, eStiff ---
      fLoc(1) = fx
      fLoc(2) = fy
      fLoc(3) = fz
c
      kLoc = ZERO
      kLoc(1, 1) = kxx
      kLoc(1, 2) = kxy
      kLoc(2, 1) = kxy
      kLoc(2, 2) = kyy
      kLoc(3, 3) = kzz
c
      do i = 1, 3
         fGlob(i) = Tmat(i, 1)*fLoc(1) + Tmat(i, 2)*fLoc(2)
     &            + Tmat(i, 3)*fLoc(3)
      enddo
c
      do i = 1, 3
         do j = 1, 3
            tmpM(i, j) = Tmat(i, 1)*kLoc(1, j) + Tmat(i, 2)*kLoc(2, j)
     &                 + Tmat(i, 3)*kLoc(3, j)
         enddo
      enddo
      do i = 1, 3
         do j = 1, 3
            kGlob(i, j) = tmpM(i, 1)*Tmat(j, 1) + tmpM(i, 2)*Tmat(j, 2)
     &                  + tmpM(i, 3)*Tmat(j, 3)
         enddo
      enddo
c
      if (keyMtx(6) .eq. 1) then
         do i = 1, 3
            fInt(i)     = -fGlob(i)
            fInt(3 + i) =  fGlob(i)
         enddo
      endif
c
      if (keyMtx(1) .eq. 1) then
         do i = 1, 3
            do j = 1, 3
               eStiff(i,     j)     =  kGlob(i, j)
               eStiff(i,     3 + j) = -kGlob(i, j)
               eStiff(3 + i, j)     = -kGlob(i, j)
               eStiff(3 + i, 3 + j) =  kGlob(i, j)
            enddo
         enddo
      endif
c
c     --- 4. Post-processing results & energy ---
      if (nRsltVar .ge. 10) then
         RsltVar(1)  = ux
         RsltVar(2)  = uy
         RsltVar(3)  = uz
         RsltVar(4)  = fx
         RsltVar(5)  = fy
         RsltVar(6)  = fz
         RsltVar(7)  = kxx
         RsltVar(8)  = kyy
         RsltVar(9)  = kzz
         RsltVar(10) = totWork
      endif
      if (nElEng .ge. 1) then
         elEnergy(1) = totWork
      endif
c
c     --- 5. Commit history variables ONLY when substep converges ---
      if (keyHisUpd .eq. 1) then
         do m = 1, nSpr
            saveVars(2 * m - 1) = uTrH(m)
            saveVars(2 * m)     = fTrH(m)
         enddo
         saveVars(33) = uz
         saveVars(34) = fz
         saveVars(35) = totWork
         saveVars(36) = ONE
      endif
c
      return
      end
c
c=======================================================================
c     Helper 1: Overflow-safe sigmoid and softplus
c=======================================================================
      double precision function vrm_sigmoid(x)
      implicit none
      double precision, intent(in) :: x
      double precision :: z
      if (x .ge. 0.0d0) then
         z = dexp(-dmin1(x, 700.0d0))
         vrm_sigmoid = 1.0d0 / (1.0d0 + z)
      else
         z = dexp(dmax1(x, -700.0d0))
         vrm_sigmoid = z / (1.0d0 + z)
      endif
      return
      end
c
      double precision function vrm_softplus(x)
      implicit none
      double precision, intent(in) :: x
      if (x .gt. 35.0d0) then
         vrm_softplus = x
      elseif (x .lt. -35.0d0) then
         vrm_softplus = dexp(dmax1(x, -700.0d0))
      else
         vrm_softplus = dlog(1.0d0 + dexp(x))
      endif
      return
      end
c
c=======================================================================
c     Helper 2: C1-smooth symmetric sinh hardening with EXP_ARG_CAP
c=======================================================================
      subroutine vrm_sinh_hard(u, beta1, beta2, fHard, dfHard)
      implicit none
      double precision, intent(in)  :: u, beta1, beta2
      double precision, intent(out) :: fHard, dfHard
      double precision, parameter :: CAP = 20.0d0
      double precision :: x, ax, ep, em, sgn, ec, emc, fCap, dfCap, uCap
c
      if (beta1 .eq. 0.0d0 .or. beta2 .eq. 0.0d0) then
         fHard  = 0.0d0
         dfHard = 0.0d0
         return
      endif
      x  = beta2 * u
      ax = dabs(x)
      if (ax .le. CAP) then
         ep     = dexp(x)
         em     = 1.0d0 / ep
         fHard  = beta1 * (ep - em)
         dfHard = beta1 * beta2 * (ep + em)
      else
         if (x .gt. 0.0d0) then
            sgn = 1.0d0
         else
            sgn = -1.0d0
         endif
         ec     = dexp(CAP)
         emc    = 1.0d0 / ec
         fCap   = sgn * beta1 * (ec - emc)
         dfCap  = beta1 * beta2 * (ec + emc)
         uCap   = sgn * (CAP / beta2)
         fHard  = fCap + dfCap * (u - uCap)
         dfHard = dfCap
      endif
      return
      end
c
c=======================================================================
c     Helper 3: C1-smooth one-sided exponential hardening (uPos >= 0)
c=======================================================================
      subroutine vrm_onesided_hard(uPos, beta1, beta2, val, dval)
      implicit none
      double precision, intent(in)  :: uPos, beta1, beta2
      double precision, intent(out) :: val, dval
      double precision, parameter :: CAP = 20.0d0
      double precision :: x, ex, ec, vCap, dvCap, uCap
c
      if (uPos .le. 0.0d0 .or. beta1 .eq. 0.0d0
     &    .or. beta2 .eq. 0.0d0) then
         val  = 0.0d0
         dval = 0.0d0
         return
      endif
      x = beta2 * uPos
      if (x .le. CAP) then
         ex   = dexp(x)
         val  = beta1 * (ex - 1.0d0 - x)
         dval = beta1 * beta2 * (ex - 1.0d0)
      else
         ec    = dexp(CAP)
         vCap  = beta1 * (ec - 1.0d0 - CAP)
         dvCap = beta1 * beta2 * (ec - 1.0d0)
         uCap  = CAP / beta2
         val   = vCap + dvCap * (uPos - uCap)
         dval  = dvCap
      endif
      return
      end
c
c=======================================================================
c     Helper 4: Symmetric 1D VRM closed-form step
c=======================================================================
      subroutine vrm_sym_bounds(u, kb, f0, beta1, beta2, cp, cm, dcp)
      implicit none
      double precision, intent(in)  :: u, kb, f0, beta1, beta2
      double precision, intent(out) :: cp, cm, dcp
      double precision :: fH, dfH, fMid
      external vrm_sinh_hard
c
      call vrm_sinh_hard(u, beta1, beta2, fH, dfH)
      fMid = kb * u + fH
      cp   = fMid + f0
      cm   = fMid - f0
      dcp  = kb + dfH
      return
      end
c
      subroutine vrm_sym_step(uTr, uPr, fPr, kb, f0, alpha, b1, b2,
     &                        minKt, fTr, ktTr)
      implicit none
      double precision, intent(in)  :: uTr, uPr, fPr, kb, f0, alpha
      double precision, intent(in)  :: b1, b2, minKt
      double precision, intent(out) :: fTr, ktTr
      double precision :: du, cpTr, cmTr, dcpTr, cpPr, cmPr, dmy
      double precision :: decay, gap, ktP, ktM
      external vrm_sym_bounds
c
      du = uTr - uPr
      call vrm_sym_bounds(uTr, kb, f0, b1, b2, cpTr, cmTr, dcpTr)
c
      if (du .gt. 0.0d0) then
         call vrm_sym_bounds(uPr, kb, f0, b1, b2, cpPr, cmPr, dmy)
         decay = dexp(-dmin1(alpha * du, 700.0d0))
         gap   = cpPr - fPr
         fTr   = cpTr - gap * decay
         ktTr  = dcpTr + alpha * (cpTr - fTr)
      elseif (du .lt. 0.0d0) then
         call vrm_sym_bounds(uPr, kb, f0, b1, b2, cpPr, cmPr, dmy)
         decay = dexp(-dmin1(alpha * (-du), 700.0d0))
         gap   = fPr - cmPr
         fTr   = cmTr + gap * decay
         ktTr  = dcpTr + alpha * (fTr - cmTr)
      else
         fTr  = fPr
         ktP  = dcpTr + alpha * dmax1(cpTr - fPr, 0.0d0)
         ktM  = dcpTr + alpha * dmax1(fPr - cmTr, 0.0d0)
         ktTr = 0.5d0 * (ktP + ktM)
      endif
      ktTr = dmax1(ktTr, minKt)
      return
      end
c
c=======================================================================
c     Helper 5: C1 non-negative ramp & Asymmetric / Leaf 1D VRM (Z axis)
c=======================================================================
      subroutine vrm_pos_ramp(x, gamma_p, phi, dphi)
      implicit none
      double precision, intent(in)  :: x, gamma_p
      double precision, intent(out) :: phi, dphi
      double precision :: gx, em
      if (x .le. 0.0d0) then
         phi  = 0.0d0
         dphi = 0.0d0
      else
         gx   = dmin1(gamma_p * x, 700.0d0)
         em   = dexp(-gx)
         phi  = x - (1.0d0 - em) / gamma_p
         dphi = 1.0d0 - em
      endif
      return
      end
c
      subroutine vrm_asym_bounds(u, kv_bt, kv_bc, gamma_s, u_s,
     &                           fv_0t, fv_0c, b1_vt, b2_vt,
     &                           b1_vc, b2_vc, eta_t, eta_c,
     &                           cp, cm, dcp, dcm)
      implicit none
      double precision, intent(in)  :: u, kv_bt, kv_bc, gamma_s, u_s
      double precision, intent(in)  :: fv_0t, fv_0c, b1_vt, b2_vt
      double precision, intent(in)  :: b1_vc, b2_vc, eta_t, eta_c
      double precision, intent(out) :: cp, cm, dcp, dcm
      double precision :: z, z0, sig, spZ, spZ0, fLin, dfLin
      double precision :: fH, dfH, fHc, dfHc, fMid, dfMid
      double precision :: hBase, dhBase, hLeaf, dhLeaf, h, dh
      double precision :: gamma_p, phi, dphi
      double precision, external :: vrm_sigmoid, vrm_softplus
      external vrm_onesided_hard, vrm_pos_ramp
c
      z    = gamma_s * (u - u_s)
      z0   = -gamma_s * u_s
      sig  = vrm_sigmoid(z)
      spZ  = vrm_softplus(z)
      spZ0 = vrm_softplus(z0)
c
      fLin  = kv_bc * u + ((kv_bt - kv_bc) / gamma_s) * (spZ - spZ0)
      dfLin = kv_bc + (kv_bt - kv_bc) * sig
c
      if (u .ge. 0.0d0) then
         call vrm_onesided_hard(u, b1_vt, b2_vt, fH, dfH)
      else
         call vrm_onesided_hard(-u, b1_vc, b2_vc, fHc, dfHc)
         fH  = -fHc
         dfH =  dfHc
      endif
c
      fMid  = fLin + fH
      dfMid = dfLin + dfH
c
      hBase  = fv_0c + (fv_0t - fv_0c) * sig
      dhBase = (fv_0t - fv_0c) * gamma_s * sig * (1.0d0 - sig)
c
      if (eta_t .gt. 0.0d0 .or. eta_c .gt. 0.0d0) then
         gamma_p = dmax1(gamma_s, 0.5d0)
         if (u .ge. 0.0d0) then
            call vrm_pos_ramp(u, gamma_p, phi, dphi)
            hLeaf  = eta_t * phi
            dhLeaf = eta_t * dphi
         else
            call vrm_pos_ramp(-u, gamma_p, phi, dphi)
            hLeaf  =  eta_c * phi
            dhLeaf = -eta_c * dphi
         endif
      else
         hLeaf  = 0.0d0
         dhLeaf = 0.0d0
      endif
c
      h   = hBase + hLeaf
      dh  = dhBase + dhLeaf
      cp  = fMid + h
      cm  = fMid - h
      dcp = dfMid + dh
      dcm = dfMid - dh
      return
      end
c
      subroutine vrm_asym_step(uTr, uPr, fPr, kv_bt, kv_bc, gamma_s,
     &                         u_s, fv_0t, fv_0c, alpha_vp, alpha_vm,
     &                         b1_vt, b2_vt, b1_vc, b2_vc,
     &                         eta_t, eta_c, minKt, fTr, ktTr)
      implicit none
      double precision, intent(in)  :: uTr, uPr, fPr
      double precision, intent(in)  :: kv_bt, kv_bc, gamma_s, u_s
      double precision, intent(in)  :: fv_0t, fv_0c, alpha_vp, alpha_vm
      double precision, intent(in)  :: b1_vt, b2_vt, b1_vc, b2_vc
      double precision, intent(in)  :: eta_t, eta_c, minKt
      double precision, intent(out) :: fTr, ktTr
      double precision :: du, cpTr, cmTr, dcpTr, dcmTr
      double precision :: cpPr, cmPr, dmy1, dmy2, decay, gap, ktP, ktM
      external vrm_asym_bounds
c
      du = uTr - uPr
      call vrm_asym_bounds(uTr, kv_bt, kv_bc, gamma_s, u_s,
     &                     fv_0t, fv_0c, b1_vt, b2_vt, b1_vc, b2_vc,
     &                     eta_t, eta_c, cpTr, cmTr, dcpTr, dcmTr)
c
      if (du .gt. 0.0d0) then
         call vrm_asym_bounds(uPr, kv_bt, kv_bc, gamma_s, u_s,
     &                        fv_0t, fv_0c, b1_vt, b2_vt, b1_vc, b2_vc,
     &                        eta_t, eta_c, cpPr, cmPr, dmy1, dmy2)
         decay = dexp(-dmin1(alpha_vp * du, 700.0d0))
         gap   = cpPr - fPr
         fTr   = cpTr - gap * decay
         ktTr  = dcpTr + alpha_vp * (cpTr - fTr)
      elseif (du .lt. 0.0d0) then
         call vrm_asym_bounds(uPr, kv_bt, kv_bc, gamma_s, u_s,
     &                        fv_0t, fv_0c, b1_vt, b2_vt, b1_vc, b2_vc,
     &                        eta_t, eta_c, cpPr, cmPr, dmy1, dmy2)
         decay = dexp(-dmin1(alpha_vm * (-du), 700.0d0))
         gap   = fPr - cmPr
         fTr   = cmTr + gap * decay
         ktTr  = dcmTr + alpha_vm * (fTr - cmTr)
      else
         fTr  = fPr
         ktP  = dcpTr + alpha_vp * dmax1(cpTr - fPr, 0.0d0)
         ktM  = dcmTr + alpha_vm * dmax1(fPr - cmTr, 0.0d0)
         ktTr = 0.5d0 * (ktP + ktM)
      endif
      ktTr = dmax1(ktTr, minKt)
      return
      end
