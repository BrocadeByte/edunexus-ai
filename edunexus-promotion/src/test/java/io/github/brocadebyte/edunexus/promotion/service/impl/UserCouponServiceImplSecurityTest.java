package io.github.brocadebyte.edunexus.promotion.service.impl;

import com.baomidou.mybatisplus.core.conditions.Wrapper;
import io.github.brocadebyte.edunexus.common.autoconfigure.mq.RabbitMqHelper;
import io.github.brocadebyte.edunexus.common.exceptions.BizIllegalException;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.promotion.domain.po.UserCoupon;
import io.github.brocadebyte.edunexus.promotion.enums.UserCouponStatus;
import io.github.brocadebyte.edunexus.promotion.mapper.CouponMapper;
import io.github.brocadebyte.edunexus.promotion.mapper.UserCouponMapper;
import io.github.brocadebyte.edunexus.promotion.service.IExchangeCodeService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.*;

class UserCouponServiceImplSecurityTest {

    private CouponMapper couponMapper;
    private UserCouponMapper userCouponMapper;
    private UserCouponServiceImpl service;

    @BeforeEach
    void setUp() {
        couponMapper = mock(CouponMapper.class);
        userCouponMapper = mock(UserCouponMapper.class);
        service = new UserCouponServiceImpl(
                couponMapper,
                mock(IExchangeCodeService.class),
                mock(StringRedisTemplate.class),
                mock(RabbitMqHelper.class)
        );
        ReflectionTestUtils.setField(service, "baseMapper", userCouponMapper);
        UserContext.setUser(42L);
    }

    @AfterEach
    void tearDown() {
        UserContext.removeUser();
    }

    @Test
    @SuppressWarnings("unchecked")
    void writeOffRejectsCouponsNotOwnedAndUsableByCurrentUser() {
        when(userCouponMapper.selectList(any(Wrapper.class))).thenReturn(List.of());

        assertThrows(BizIllegalException.class, () -> service.writeOffCoupon(List.of(301L)));

        verify(userCouponMapper, never()).update(any(), any());
        verify(couponMapper, never()).incrUsedNum(anyList(), anyInt());
    }

    @Test
    @SuppressWarnings("unchecked")
    void writeOffRequiresEveryCouponToBeUpdatedAtomically() {
        LocalDateTime now = LocalDateTime.now();
        UserCoupon coupon = new UserCoupon()
                .setId(301L)
                .setUserId(42L)
                .setCouponId(11L)
                .setStatus(UserCouponStatus.UNUSED)
                .setTermBeginTime(now.minusDays(1))
                .setTermEndTime(now.plusDays(1));
        when(userCouponMapper.selectList(any(Wrapper.class))).thenReturn(List.of(coupon));
        when(userCouponMapper.update(isNull(), any(Wrapper.class))).thenReturn(0);

        assertThrows(BizIllegalException.class, () -> service.writeOffCoupon(List.of(301L)));

        verify(couponMapper, never()).incrUsedNum(anyList(), anyInt());
    }
}
