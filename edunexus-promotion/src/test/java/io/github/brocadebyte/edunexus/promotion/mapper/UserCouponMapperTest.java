package io.github.brocadebyte.edunexus.promotion.mapper;

import io.github.brocadebyte.edunexus.promotion.domain.po.Coupon;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.List;

@SpringBootTest
class UserCouponMapperTest {

    @Autowired
    private UserCouponMapper userCouponMapper;

    @Test
    void queryMyCoupons() {
        List<Coupon> cs = userCouponMapper.queryMyCoupons(2L);
        System.out.println("cs = " + cs);
    }
}