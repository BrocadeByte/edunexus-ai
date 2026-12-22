package io.github.brocadebyte.edunexus.promotion.mapper;

import io.github.brocadebyte.edunexus.promotion.domain.po.Coupon;
import io.github.brocadebyte.edunexus.promotion.domain.po.UserCoupon;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import io.github.brocadebyte.edunexus.promotion.enums.UserCouponStatus;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

/**
 * <p>
 * 用户领取优惠券的记录，是真正使用的优惠券信息 Mapper 接口
 * </p>
 *
 * @author 虎哥
 */
public interface UserCouponMapper extends BaseMapper<UserCoupon> {

    List<Coupon> queryMyCoupons(@Param("userId") Long userId);

    List<Coupon> queryCouponByUserCouponIds(
            @Param("userCouponIds") List<Long> userCouponIds,
            @Param("status") UserCouponStatus status,
            @Param("userId") Long userId);

    List<Coupon> queryUsableCouponByUserCouponIds(
            @Param("userCouponIds") List<Long> userCouponIds,
            @Param("userId") Long userId,
            @Param("now") LocalDateTime now);
}
