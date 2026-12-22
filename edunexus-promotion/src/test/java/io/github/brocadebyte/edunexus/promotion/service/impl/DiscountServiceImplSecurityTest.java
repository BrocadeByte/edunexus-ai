package io.github.brocadebyte.edunexus.promotion.service.impl;

import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCouponDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCourseDTO;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.promotion.mapper.UserCouponMapper;
import io.github.brocadebyte.edunexus.promotion.service.ICouponScopeService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.util.List;
import java.util.concurrent.Executor;

import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;

class DiscountServiceImplSecurityTest {

    @AfterEach
    void tearDown() {
        UserContext.removeUser();
    }

    @Test
    void discountCalculationIsScopedToCurrentUserAndValidTime() {
        UserCouponMapper mapper = mock(UserCouponMapper.class);
        ICouponScopeService scopeService = mock(ICouponScopeService.class);
        Executor directExecutor = Runnable::run;
        DiscountServiceImpl service = new DiscountServiceImpl(mapper, scopeService, directExecutor);
        UserContext.setUser(42L);
        when(mapper.queryUsableCouponByUserCouponIds(
                eq(List.of(301L)), eq(42L), any(LocalDateTime.class)))
                .thenReturn(List.of());

        var result = service.queryDiscountDetailByOrder(new OrderCouponDTO(
                List.of(301L),
                List.of(new OrderCourseDTO().setId(7L).setCateId(3L).setPrice(10_000))
        ));

        assertNull(result);
        verify(mapper).queryUsableCouponByUserCouponIds(
                eq(List.of(301L)), eq(42L), any(LocalDateTime.class));
        verifyNoInteractions(scopeService);
    }
}
